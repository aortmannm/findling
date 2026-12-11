package io.github.aortmannm.findling

import java.net.URI
import java.net.URISyntaxException

/** The Findling server the app loads, as the owner typed it. */
sealed interface Server {
    /** [url] is normalised (scheme and host lowercase, path ends in `/`). */
    data class Valid(val url: String, val insecure: Boolean) : Server

    data class Invalid(val reason: String) : Server

    companion object {
        /** "localhost:8080" has no scheme; only "x://" counts as one. */
        private val SCHEME = Regex("^[a-zA-Z][a-zA-Z0-9+.-]*://")

        fun parse(input: String): Server {
            val text = input.trim()
            if (text.isEmpty()) return Invalid("Enter the address of your Findling server.")
            val uri = parseUri(if (SCHEME.containsMatchIn(text)) text else "https://$text")
                ?: return Invalid("That is not a valid address.")
            val scheme = uri.scheme?.lowercase()
            if (scheme != "http" && scheme != "https") return Invalid("Use an http:// or https:// address.")
            val host = uri.host ?: return Invalid("That is not a valid address.")
            if (uri.rawUserInfo != null) return Invalid("Leave out user name and password; you sign in inside the app.")
            val port = if (uri.port == -1 || uri.port == defaultPort(scheme)) "" else ":${uri.port}"
            val path = uri.rawPath.orEmpty().let { if (it.endsWith("/")) it else "$it/" }
            return Valid("$scheme://${host.lowercase()}$port$path", insecure = scheme == "http")
        }
    }
}

/** Where a navigation from the page goes. */
enum class Route {
    /** Findling itself: load it in the WebView. */
    INSIDE,

    /** Another site or an app link: hand it to Android (default browser or the claiming app). */
    OUTSIDE,

    /** An `intent:` URL (a service's own app, with a web fallback). */
    INTENT,

    /** A local scheme the page has no business opening. */
    BLOCK,
}

fun route(url: String, server: String): Route =
    when (url.substringBefore(':', "").lowercase()) {
        "http", "https" -> {
            val own = origin(server)
            if (own != null && origin(url) == own) Route.INSIDE else Route.OUTSIDE
        }
        "intent" -> Route.INTENT
        "about" -> Route.INSIDE
        "", "file", "content", "javascript", "data", "blob" -> Route.BLOCK
        else -> Route.OUTSIDE
    }

/** scheme://host:port with the default port filled in, or null for an unparsable URL. */
fun origin(url: String): String? {
    val uri = parseUri(url) ?: return null
    val scheme = uri.scheme?.lowercase() ?: return null
    val host = uri.host?.lowercase() ?: return null
    val port = if (uri.port == -1) defaultPort(scheme) else uri.port
    return "$scheme://$host:$port"
}

/** A file name from the page, safe to use in the app's cache directory. */
fun safeFileName(name: String): String {
    val base = name.substringAfterLast('/').substringAfterLast('\\')
    val clean = base.filter { it >= ' ' && it !in "\\/:*?\"<>|" }.trim().trimStart('.')
    if (clean.isEmpty()) return "file"
    if (clean.length <= MAX_NAME) return clean
    val ext = clean.substringAfterLast('.', "").take(10)
    return if (ext.isEmpty()) clean.take(MAX_NAME) else clean.take(MAX_NAME - ext.length - 1) + "." + ext
}

private const val MAX_NAME = 100

private fun defaultPort(scheme: String): Int = if (scheme == "http") 80 else 443

private fun parseUri(text: String): URI? =
    try {
        URI(text)
    } catch (_: URISyntaxException) {
        null
    }
