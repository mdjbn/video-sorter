package com.videosorter.app

import android.os.Bundle
import android.os.Handler
import android.os.Looper
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.activity.enableEdgeToEdge
import androidx.compose.animation.AnimatedContent
import androidx.compose.animation.core.tween
import androidx.compose.animation.fadeIn
import androidx.compose.animation.fadeOut
import androidx.compose.animation.slideInVertically
import androidx.compose.animation.slideOutVertically
import androidx.compose.animation.togetherWith
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.key
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.platform.LocalContext
import coil.Coil
import coil.ImageLoader
import androidx.compose.runtime.DisposableEffect
import com.videosorter.app.data.Api
import com.videosorter.app.data.AuthEvents
import com.videosorter.app.data.Session
import com.videosorter.app.ui.LoginScreen
import com.videosorter.app.ui.MainScreen
import com.videosorter.app.ui.VideoSorterTheme
import okhttp3.OkHttpClient

class MainActivity : ComponentActivity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        enableEdgeToEdge()
        installImageLoader()
        installUserAgent()
        // 播放缓存（预加载写入、播放读取）：上限取自「设置 → 缓存与储存 → 本机播放缓存上限」，
        // 改完之后下次进播放页（或下次启动 App）才按新上限重建
        com.videosorter.app.data.MediaCache.init(applicationContext)
        com.videosorter.app.data.Preloader.attach(applicationContext)
        setContent { AppRoot() }
    }

    /**
     * 给所有 API 请求带上自己的 User-Agent。服务端按 UA 认「同一台设备」：
     * 同一浏览器/同一台手机重复登录只保留一条记录；不带的话所有安卓机的
     * OkHttp 默认 UA 一模一样，两台设备会被认成同一台、互相顶下线。
     * ANDROID_ID 在同一台设备上是稳定的（重装不变），用来区分同型号的两台机器。
     */
    private fun installUserAgent() {
        val model = android.os.Build.MODEL ?: "Android"
        val sys = "Android ${android.os.Build.VERSION.RELEASE ?: ""}".trim()
        val installId = runCatching {
            android.provider.Settings.Secure.getString(contentResolver, android.provider.Settings.Secure.ANDROID_ID)
        }.getOrNull()?.takeLast(6) ?: ""
        val ver = runCatching {
            packageManager.getPackageInfo(packageName, 0).versionName
        }.getOrNull() ?: ""
        com.videosorter.app.data.Api.userAgent =
            "VideoSorter-App/$ver ($sys; $model; ${installId})"
    }

    /**
     * 缩略图接口也要 Bearer 令牌（`/api/videos/{id}/thumb` 未登录返回 401），
     * 而 Coil 自己的 OkHttpClient 不带任何请求头 → 列表缩略图全空白。
     * 这里给它挂一个拦截器，token 每次请求时实时读取（登录/切换服务器后自动生效）。
     */
    private fun installImageLoader() {
        val session = Session(this)
        val client = OkHttpClient.Builder()
            .addInterceptor { chain ->
                val req = chain.request()
                val token = session.token(session.current)
                if (req.url.encodedPath.startsWith("/api/") && token.isNotEmpty()) {
                    chain.proceed(req.newBuilder().header("Authorization", "Bearer $token").build())
                } else {
                    chain.proceed(req)
                }
            }
            .build()
        Coil.setImageLoader(ImageLoader.Builder(this).okHttpClient(client).build())
    }
}

@Composable
private fun AppRoot() {
    val ctx = LocalContext.current
    val session = remember { Session(ctx) }
    var themeMode by remember { mutableStateOf(session.theme) }
    var api by remember { mutableStateOf<Api?>(null) }

    // 启动时若有已保存的服务器 + 未过期的令牌，直接用（勾了「七天内保持登录」才落盘）
    remember {
        val saved = session.current
        if (saved.isNotBlank()) {
            val token = session.validToken(saved)
            if (token.isNotBlank()) api = Api(saved, token)
        }
        true
    }

    // 任意接口 401 → 清令牌回登录页（在后台线程触发，必须切回主线程改 Compose 状态）
    val mainHandler = remember { Handler(Looper.getMainLooper()) }
    DisposableEffect(Unit) {
        AuthEvents.onUnauthorized = {
            mainHandler.post {
                session.current.let { session.clearToken(it) }
                api = null
            }
        }
        onDispose { AuthEvents.onUnauthorized = null }
    }

    VideoSorterTheme(mode = themeMode) {
        // 登录 ↔ 主界面之间加过渡动画（登录页从下往上淡入、退出时往下淡出）
        AnimatedContent(
            targetState = api,
            transitionSpec = {
                val enter = fadeIn(tween(300)) + slideInVertically(tween(360)) { it / 8 }
                val exit = fadeOut(tween(200)) + slideOutVertically(tween(360)) { -it / 8 }
                enter togetherWith exit
            },
            label = "auth",
        ) { current ->
            if (current == null) {
                LoginScreen(
                    session = session,
                    themeMode = themeMode,
                    onThemeChange = { themeMode = it; session.theme = it },
                    onLoggedIn = { a, user ->
                        session.addServer(a.base)
                        session.setTokenWithExpiry(
                            a.token ?: "", a.base,
                            keepDays = if (session.keepLogin) 7 else 0,
                        )
                        session.setLastUser(user, a.base)
                        api = a
                    },
                )
            } else {
                // 切换服务器时必须重建整棵子树：否则视频列表/标签等状态会沿用上一个服务器的数据
                // （表现为列表里还是旧服务器的视频，缩略图 404，直到杀掉进程重启）
                key(current.base) {
                MainScreen(
                    api = current,
                    session = session,
                    themeMode = themeMode,
                    onThemeChange = { themeMode = it; session.theme = it },
                    onLogout = {
                        session.clearToken(current.base)
                        api = null
                    },
                    onSwitchServer = { url ->
                        session.current = url
                        val token = session.validToken(url)
                        api = if (token.isNotBlank()) Api(url, token) else null
                    },
                )
                }
            }
        }
    }
}
