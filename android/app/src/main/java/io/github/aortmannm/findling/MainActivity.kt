package io.github.aortmannm.findling

import android.annotation.SuppressLint
import android.app.AlertDialog
import android.app.DownloadManager
import android.content.ActivityNotFoundException
import android.content.Intent
import android.graphics.Bitmap
import android.net.Uri
import android.net.http.SslError
import android.os.Bundle
import android.os.Environment
import android.os.Message
import android.text.InputType
import android.util.Base64
import android.view.Gravity
import android.view.ViewGroup.LayoutParams.MATCH_PARENT
import android.view.ViewGroup.LayoutParams.WRAP_CONTENT
import android.view.inputmethod.EditorInfo
import android.webkit.CookieManager
import android.webkit.MimeTypeMap
import android.webkit.ServiceWorkerController
import android.webkit.SslErrorHandler
import android.webkit.URLUtil
import android.webkit.WebChromeClient
import android.webkit.WebResourceError
import android.webkit.WebResourceRequest
import android.webkit.WebSettings
import android.webkit.WebView
import android.webkit.WebViewClient
import android.widget.Button
import android.widget.EditText
import android.widget.FrameLayout
import android.widget.LinearLayout
import android.widget.TextView
import android.widget.Toast
import androidx.activity.ComponentActivity
import androidx.activity.addCallback
import androidx.activity.enableEdgeToEdge
import androidx.core.content.FileProvider
import androidx.core.view.ViewCompat
import androidx.core.view.WindowCompat
import androidx.core.view.WindowInsetsCompat
import androidx.webkit.WebViewCompat
import androidx.webkit.WebViewFeature
import org.json.JSONException
import org.json.JSONObject
import java.io.File
import java.net.URI
import java.net.URISyntaxException
import java.util.concurrent.Executors

/**
 * Findling in a WebView. Findling's own pages stay inside; every other link goes to
 * Android, which opens the default browser (or an app that claims the link) without a
 * picker. A web app can't do that, which is why this app exists.
 */
class MainActivity : ComponentActivity() {
    private lateinit var root: FrameLayout
    private var web: WebView? = null
    private var server: String? = null
    private val prefs by lazy { getSharedPreferences("findling", MODE_PRIVATE) }
    private val io = Executors.newSingleThreadExecutor()

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        enableEdgeToEdge()
        root = FrameLayout(this)
        root.setBackgroundColor(getColor(R.color.background))
        setContentView(root)
        ViewCompat.setOnApplyWindowInsetsListener(root) { view, insets ->
            val types = WindowInsetsCompat.Type.systemBars() or
                WindowInsetsCompat.Type.displayCutout() or
                WindowInsetsCompat.Type.ime()
            val bars = insets.getInsets(types)
            view.setPadding(bars.left, bars.top, bars.right, bars.bottom)
            WindowInsetsCompat.CONSUMED
        }
        onBackPressedDispatcher.addCallback(this) {
            val view = web
            if (view != null && view.canGoBack()) {
                view.goBack()
            } else {
                isEnabled = false
                onBackPressedDispatcher.onBackPressed()
                isEnabled = true
            }
        }
        val saved = prefs.getString(KEY_SERVER, null)
        if (saved == null || intent?.action == ACTION_CHANGE_SERVER) showSetup(saved) else showWeb(saved, savedInstanceState)
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        setIntent(intent)
        if (intent.action == ACTION_CHANGE_SERVER) showSetup(server ?: prefs.getString(KEY_SERVER, null))
    }

    override fun onSaveInstanceState(outState: Bundle) {
        super.onSaveInstanceState(outState)
        web?.saveState(outState)
    }

    override fun onPause() {
        super.onPause()
        web?.onPause()
        CookieManager.getInstance().flush()
    }

    override fun onResume() {
        super.onResume()
        web?.onResume()
    }

    override fun onDestroy() {
        destroyWeb()
        io.shutdown()
        super.onDestroy()
    }

    // --- First run: the server address -------------------------------------------------

    private fun showSetup(current: String?) {
        destroyWeb()
        val input = EditText(this).apply {
            hint = getString(R.string.setup_example)
            inputType = InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_VARIATION_URI
            imeOptions = EditorInfo.IME_ACTION_GO
            isSingleLine = true
            setText(current.orEmpty())
        }
        val connect = Button(this).apply { text = getString(R.string.connect) }
        val form = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            gravity = Gravity.CENTER_VERTICAL
            setPadding(dp(24), dp(24), dp(24), dp(24))
            addView(TextView(context).apply {
                text = getString(R.string.setup_title)
                textSize = 22f
            })
            addView(TextView(context).apply {
                text = getString(R.string.setup_hint)
                setPadding(0, dp(8), 0, dp(16))
            })
            addView(input, MATCH_PARENT, WRAP_CONTENT)
            addView(connect, WRAP_CONTENT, WRAP_CONTENT)
        }
        root.removeAllViews()
        root.addView(form, MATCH_PARENT, MATCH_PARENT)
        connect.setOnClickListener { submit(input) }
        input.setOnEditorActionListener { _, action, _ ->
            (action == EditorInfo.IME_ACTION_GO).also { if (it) submit(input) }
        }
    }

    private fun submit(input: EditText) {
        when (val parsed = Server.parse(input.text.toString())) {
            is Server.Invalid -> input.error = parsed.reason
            is Server.Valid ->
                if (!parsed.insecure) {
                    use(parsed.url)
                } else {
                    AlertDialog.Builder(this)
                        .setTitle(R.string.http_title)
                        .setMessage(R.string.http_warning)
                        .setPositiveButton(R.string.http_continue) { _, _ -> use(parsed.url) }
                        .setNegativeButton(android.R.string.cancel, null)
                        .show()
                }
        }
    }

    private fun use(url: String) {
        prefs.edit().putString(KEY_SERVER, url).apply()
        showWeb(url, null)
    }

    // --- Findling in the WebView -------------------------------------------------------

    @SuppressLint("SetJavaScriptEnabled")
    private fun showWeb(url: String, state: Bundle?) {
        destroyWeb()
        server = url
        val view = WebView(this)
        with(view.settings) {
            javaScriptEnabled = true
            domStorageEnabled = true
            allowFileAccess = false
            allowContentAccess = false
            mixedContentMode = WebSettings.MIXED_CONTENT_NEVER_ALLOW
            setGeolocationEnabled(false)
            // window.open and target=_blank arrive in onCreateWindow, which sends them on.
            setSupportMultipleWindows(true)
            javaScriptCanOpenWindowsAutomatically = true
            userAgentString = "$userAgentString FindlingAndroid/${BuildConfig.VERSION_NAME}"
        }
        ServiceWorkerController.getInstance().serviceWorkerWebSettings.apply {
            allowFileAccess = false
            allowContentAccess = false
        }
        CookieManager.getInstance().apply {
            setAcceptCookie(true)
            setAcceptThirdPartyCookies(view, false)
        }
        WebView.setWebContentsDebuggingEnabled(BuildConfig.DEBUG)
        view.webViewClient = Client()
        view.webChromeClient = Chrome()
        view.setDownloadListener { link, userAgent, disposition, mime, _ -> download(link, userAgent, disposition, mime) }
        // The page's channel to the app, injected for Findling's own origin only.
        if (WebViewFeature.isFeatureSupported(WebViewFeature.WEB_MESSAGE_LISTENER)) {
            WebViewCompat.addWebMessageListener(view, BRIDGE, setOf(originRule(url))) { _, message, _, isMainFrame, _ ->
                val data = message.data
                if (isMainFrame && data != null) onMessage(data)
            }
        }
        web = view
        root.removeAllViews()
        root.addView(view, MATCH_PARENT, MATCH_PARENT)
        if (state == null || view.restoreState(state) == null) view.loadUrl(url)
    }

    private fun destroyWeb() {
        web?.let {
            root.removeView(it)
            it.destroy()
        }
        web = null
    }

    /** True when the navigation was handled outside the WebView (or refused). */
    private fun navigate(url: String): Boolean {
        val own = server ?: return true
        return when (route(url, own)) {
            Route.INSIDE -> false
            Route.OUTSIDE -> true.also { openOutside(url) }
            Route.INTENT -> true.also { openIntent(url) }
            Route.BLOCK -> true
        }
    }

    /** No package: Android picks the default browser, or the app that claims the link. */
    private fun openOutside(url: String) {
        val intent = Intent(Intent.ACTION_VIEW, Uri.parse(url)).addCategory(Intent.CATEGORY_BROWSABLE)
        start(intent) ?: toast(R.string.no_app)
    }

    /** A service's own app (e.g. Home Assistant), else its web page in the browser. */
    private fun openIntent(url: String) {
        val intent = try {
            Intent.parseUri(url, Intent.URI_INTENT_SCHEME)
        } catch (_: URISyntaxException) {
            return
        }
        val fallback = intent.getStringExtra("browser_fallback_url")
        // Only what a browser would allow: no explicit component, no flags from the page.
        intent.addCategory(Intent.CATEGORY_BROWSABLE)
        intent.component = null
        intent.selector = null
        intent.flags = 0
        if (start(intent) != null) return
        if (fallback != null && fallback.matches(Regex("^https?://.*", RegexOption.IGNORE_CASE))) {
            openOutside(fallback)
        } else {
            toast(R.string.no_app)
        }
    }

    private fun start(intent: Intent): Unit? =
        try {
            startActivity(intent)
        } catch (_: ActivityNotFoundException) {
            null
        } catch (_: SecurityException) {
            null
        }

    private fun download(url: String, userAgent: String, disposition: String?, mime: String?) {
        // Files from Findling itself only; the offline copy uses the message channel.
        if (route(url, server ?: return) != Route.INSIDE) return
        val name = safeFileName(URLUtil.guessFileName(url, disposition, mime))
        val request = DownloadManager.Request(Uri.parse(url))
            .setMimeType(mime)
            .addRequestHeader("Cookie", CookieManager.getInstance().getCookie(url).orEmpty())
            .addRequestHeader("User-Agent", userAgent)
            .setNotificationVisibility(DownloadManager.Request.VISIBILITY_VISIBLE_NOTIFY_COMPLETED)
            .setDestinationInExternalPublicDir(Environment.DIRECTORY_DOWNLOADS, name)
        getSystemService(DownloadManager::class.java).enqueue(request)
        toast(R.string.downloading)
    }

    private fun showError(message: String) {
        val overlay = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            gravity = Gravity.CENTER_VERTICAL
            setPadding(dp(24), dp(24), dp(24), dp(24))
            setBackgroundColor(getColor(R.color.background))
            isClickable = true
        }
        overlay.addView(TextView(this).apply {
            text = message
            setPadding(0, 0, 0, dp(16))
        })
        overlay.addView(Button(this).apply {
            text = getString(R.string.retry)
            setOnClickListener {
                root.removeView(overlay)
                server?.let { url -> web?.loadUrl(url) }
            }
        }, WRAP_CONTENT, WRAP_CONTENT)
        overlay.addView(Button(this).apply {
            text = getString(R.string.change_server)
            setOnClickListener { showSetup(server) }
        }, WRAP_CONTENT, WRAP_CONTENT)
        root.addView(overlay, MATCH_PARENT, MATCH_PARENT)
    }

    // --- Messages from the page (web/src/lib/nativeApp.ts) ------------------------------

    private fun onMessage(data: String) {
        val message = try {
            JSONObject(data)
        } catch (_: JSONException) {
            return
        }
        when (message.optString("kind")) {
            "theme" -> applyTheme(message.optBoolean("dark"))
            "open-file" -> openFile(message.optString("name"), message.optString("type"), message.optString("data"))
        }
    }

    private fun applyTheme(dark: Boolean) {
        root.setBackgroundColor(getColor(if (dark) R.color.background_dark else R.color.background_light))
        WindowCompat.getInsetsController(window, window.decorView).apply {
            isAppearanceLightStatusBars = !dark
            isAppearanceLightNavigationBars = !dark
        }
    }

    /** A file from the offline copy: write it to the cache and open it in the phone's viewer. */
    private fun openFile(name: String, type: String, data: String) {
        io.execute {
            val dir = File(cacheDir, OPEN_DIR).apply { mkdirs() }
            val stale = System.currentTimeMillis() - STALE_MS
            dir.listFiles()?.filter { it.lastModified() < stale }?.forEach { it.delete() }
            val file = File(dir, safeFileName(name))
            try {
                file.writeBytes(Base64.decode(data, Base64.DEFAULT))
            } catch (_: IllegalArgumentException) {
                return@execute
            }
            val uri = FileProvider.getUriForFile(this, "$packageName.files", file)
            val mime = type.ifBlank { null }
                ?: MimeTypeMap.getSingleton().getMimeTypeFromExtension(file.extension.lowercase())
                ?: "application/octet-stream"
            runOnUiThread {
                val view = Intent(Intent.ACTION_VIEW)
                    .setDataAndType(uri, mime)
                    .addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
                start(view) ?: toast(R.string.no_viewer)
            }
        }
    }

    private inner class Client : WebViewClient() {
        override fun shouldOverrideUrlLoading(view: WebView, request: WebResourceRequest): Boolean =
            navigate(request.url.toString())

        // TLS errors fail closed: never proceed past a bad certificate.
        @SuppressLint("WebViewClientOnReceivedSslError")
        override fun onReceivedSslError(view: WebView, handler: SslErrorHandler, error: SslError) {
            handler.cancel()
            showError(getString(R.string.tls_error))
        }

        override fun onReceivedError(view: WebView, request: WebResourceRequest, error: WebResourceError) {
            if (request.isForMainFrame) showError(getString(R.string.load_error, error.description))
        }
    }

    private inner class Chrome : WebChromeClient() {
        /** A new window (target=_blank, window.open): catch its first URL and route it. */
        override fun onCreateWindow(view: WebView, isDialog: Boolean, isUserGesture: Boolean, resultMsg: Message): Boolean {
            val popup = WebView(this@MainActivity)
            popup.webViewClient = object : WebViewClient() {
                private var taken = false

                private fun take(url: String) {
                    if (taken) return
                    taken = true
                    if (!navigate(url)) web?.loadUrl(url)
                    popup.post { popup.destroy() }
                }

                override fun shouldOverrideUrlLoading(view: WebView, request: WebResourceRequest): Boolean {
                    take(request.url.toString())
                    return true
                }

                override fun onPageStarted(view: WebView, url: String, favicon: Bitmap?) {
                    if (url == "about:blank") return
                    view.stopLoading()
                    take(url)
                }
            }
            (resultMsg.obj as WebView.WebViewTransport).webView = popup
            resultMsg.sendToTarget()
            return true
        }
    }

    private fun toast(text: Int) = Toast.makeText(this, text, Toast.LENGTH_SHORT).show()

    private fun dp(value: Int): Int = (value * resources.displayMetrics.density).toInt()

    private companion object {
        const val KEY_SERVER = "server"
        const val ACTION_CHANGE_SERVER = "io.github.aortmannm.findling.CHANGE_SERVER"
        const val BRIDGE = "FindlingAndroid"
        const val OPEN_DIR = "open"
        const val STALE_MS = 60 * 60 * 1000L

        /** "scheme://host[:port]", the form addWebMessageListener expects. */
        fun originRule(url: String): String {
            val uri = URI(url)
            return "${uri.scheme}://${uri.host}" + if (uri.port == -1) "" else ":${uri.port}"
        }
    }
}
