package io.github.aortmannm.findling

import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

class LinksTest {
    private val server = "https://findling.example.com/"

    @Test
    fun `a server address without a scheme gets https`() {
        assertEquals(Server.Valid("https://findling.example.com/", insecure = false), Server.parse(" findling.example.com "))
        assertEquals(Server.Valid("https://localhost:8080/", insecure = false), Server.parse("localhost:8080"))
    }

    @Test
    fun `plain http is allowed for any host, but marked insecure`() {
        assertEquals(Server.Valid("http://192.0.2.10:8080/", insecure = true), Server.parse("http://192.0.2.10:8080"))
    }

    @Test
    fun `a server address keeps its path and drops query and fragment`() {
        assertEquals(Server.Valid("https://example.com/findling/", insecure = false), Server.parse("https://example.com/findling?x=1#y"))
    }

    @Test
    fun `anything but a plain http(s) address is refused`() {
        val withPassword = "https://user:pw@example.com" // privacy:allow (invented)
        for (input in listOf("", "ftp://example.com", "file:///sdcard/x", "https://", withPassword, "not a url")) {
            assertTrue(input, Server.parse(input) is Server.Invalid)
        }
    }

    @Test
    fun `links on the Findling origin stay inside the app`() {
        assertEquals(Route.INSIDE, route("https://findling.example.com/account", server))
        assertEquals(Route.INSIDE, route("https://FINDLING.example.com:443/?q=x", server))
    }

    @Test
    fun `every other web link goes to the default browser`() {
        assertEquals(Route.OUTSIDE, route("https://paperless.example.com/documents/1/details", server))
        assertEquals(Route.OUTSIDE, route("http://findling.example.com/", server))
        assertEquals(Route.OUTSIDE, route("https://findling.example.com:8443/", server))
        assertEquals(Route.OUTSIDE, route("https://findling.example.com.evil.example/", server))
    }

    @Test
    fun `app links and intent urls go to their app`() {
        assertEquals(Route.OUTSIDE, route("homeassistant://navigate/lovelace/0", server))
        assertEquals(Route.OUTSIDE, route("mailto:someone@example.com", server)) // privacy:allow
        assertEquals(Route.INTENT, route("intent://navigate/x#Intent;scheme=homeassistant;package=io.example.home;end", server))
    }

    @Test
    fun `local schemes never load`() {
        for (url in listOf("file:///data/x", "content://x/y", "javascript:alert(1)", "data:text/html,x", "blob:https://findling.example.com/1")) {
            assertEquals(url, Route.BLOCK, route(url, server))
        }
    }

    @Test
    fun `file names from the page are made safe for the cache directory`() {
        assertEquals("Rechnung 1.234.pdf", safeFileName("Rechnung 1.234.pdf"))
        assertEquals("passwd", safeFileName("../../etc/passwd"))
        assertEquals("file", safeFileName("..."))
        assertEquals("file", safeFileName(""))
        assertEquals(100, safeFileName("a".repeat(300) + ".pdf").length)
        assertTrue(safeFileName("a".repeat(300) + ".pdf").endsWith(".pdf"))
    }
}
