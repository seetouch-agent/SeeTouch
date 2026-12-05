package com.seetouch.app.settings

import org.json.JSONObject
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import java.net.URLEncoder
import java.util.Base64

/**
 * 全程离线：HTTP 传输层通过 [HostAccount.postForm] / [HostAccount.getJson] 注入，
 * 不启动服务、不访问网络，也不依赖 Android Framework。
 */
class HostAccountTest {
    @After
    fun restoreTransport() {
        HostAccount.resetTransport()
    }

    private fun jwt(exp: Long?): String {
        val payload = JSONObject().apply { if (exp != null) put("exp", exp) }.toString()
        val encoded = Base64.getUrlEncoder().withoutPadding()
            .encodeToString(payload.toByteArray(Charsets.UTF_8))
        return "header.$encoded.signature"
    }

    private fun nowSeconds(): Long = System.currentTimeMillis() / 1000L

    @Test
    fun defaultTransportFailsClosedOnMalformedEndpoint() {
        HostAccount.resetTransport()
        assertNull(HostAccount.postForm("::not-a-url::", "grant_type=refresh_token"))
        assertNull(HostAccount.getJson("::not-a-url::", "Bearer token"))
    }

    @Test
    fun pkceVerifierChallengeAndAuthorizeUrlStayConsistent() {
        val verifier = HostAccount.newVerifier()
        assertTrue(verifier.length >= 64)
        assertFalse(verifier.contains("="))
        assertFalse(verifier.contains("+"))
        assertFalse(verifier.contains("/"))

        val challenge = HostAccount.challenge(verifier)
        assertEquals(challenge, HostAccount.challenge(verifier))
        assertFalse(challenge.contains("="))

        val url = HostAccount.authorizeUrl(challenge, "state-1")
        assertTrue(url.startsWith(HostAccount.AUTHORIZE_URL))
        assertTrue(url.contains("client_id=${HostAccount.CLIENT_ID}"))
        assertTrue(url.contains("code_challenge=$challenge"))
        assertTrue(url.contains("state=state-1"))
    }

    @Test
    fun validTokenIsNotExpired() {
        assertFalse(HostAccount.isExpired(jwt(nowSeconds() + 3600)))
        assertFalse(HostAccount.isExpired(jwt(nowSeconds() + 1200), skewSeconds = 300))
    }

    @Test
    fun tokenInsideRefreshSkewIsTreatedAsExpired() {
        assertTrue(HostAccount.isExpired(jwt(nowSeconds() + 60)))
        assertTrue(HostAccount.isExpired(jwt(nowSeconds() + 120), skewSeconds = 300))
        assertFalse(HostAccount.isExpired(jwt(nowSeconds() + 120), skewSeconds = 0))
    }

    @Test
    fun expiredOrUnparsableTokenIsTreatedAsExpired() {
        assertTrue(HostAccount.isExpired(jwt(nowSeconds() - 10)))
        assertTrue(HostAccount.isExpired(""))
        assertTrue(HostAccount.isExpired("not-a-jwt"))
        assertTrue(HostAccount.isExpired("only.two"))
        assertTrue(HostAccount.isExpired("a.%%%.c"))
        assertTrue(HostAccount.isExpired(jwt(null)))
    }

    @Test
    fun refreshPostsRefreshGrantAndParsesRotatedToken() {
        var requestedUrl = ""
        var requestedBody = ""
        HostAccount.postForm = { url, body ->
            requestedUrl = url
            requestedBody = body
            """{"access_token":"new-access","refresh_token":"new-refresh","expires_in":3600}"""
        }

        val token = HostAccount.refresh("old-refresh")

        assertEquals(HostToken("new-access", "new-refresh"), token)
        assertEquals(HostAccount.TOKEN_URL, requestedUrl)
        assertTrue(requestedBody.contains("grant_type=refresh_token"))
        assertTrue(requestedBody.contains("client_id=${HostAccount.CLIENT_ID}"))
        assertTrue(requestedBody.contains("refresh_token=old-refresh"))
    }

    @Test
    fun refreshEncodesRefreshTokenAndKeepsItWhenServerOmitsRotation() {
        var requestedBody = ""
        HostAccount.postForm = { _, body ->
            requestedBody = body
            """{"access_token":"new-access"}"""
        }

        val token = HostAccount.refresh("old/refresh+token")

        assertEquals(HostToken("new-access", "old/refresh+token"), token)
        assertTrue(requestedBody.contains(
            "refresh_token=${URLEncoder.encode("old/refresh+token", "UTF-8")}"))
    }

    @Test
    fun refreshReturnsNullWhenTransportOrPayloadFails() {
        var called = false
        HostAccount.postForm = { _, _ -> called = true; null }
        assertNull(HostAccount.refresh("old-refresh"))
        assertTrue(called)

        HostAccount.postForm = { _, _ -> "not-json" }
        assertNull(HostAccount.refresh("old-refresh"))

        HostAccount.postForm = { _, _ -> """{"error":"invalid_grant"}""" }
        assertNull(HostAccount.refresh("old-refresh"))
    }

    @Test
    fun refreshNeverCallsTransportWithoutARefreshToken() {
        var called = false
        HostAccount.postForm = { _, _ -> called = true; null }
        assertNull(HostAccount.refresh(""))
        assertNull(HostAccount.refresh("   "))
        assertFalse(called)
    }

    @Test
    fun fetchUsageParsesNestedPlanAndSendsBearerToken() {
        var requestedUrl = ""
        var requestedAuthorization = ""
        HostAccount.getJson = { url, authorization ->
            requestedUrl = url
            requestedAuthorization = authorization
            """{"code":200,"data":{"plan":{"id":"pro","remaining_tokens":123456}}}"""
        }

        val usage = HostAccount.fetchUsage("access-token")

        assertEquals(HostUsage("pro", 123456L), usage)
        assertEquals(HostAccount.USAGE_URL, requestedUrl)
        assertEquals("Bearer access-token", requestedAuthorization)
    }

    @Test
    fun fetchUsageSupportsFlatPayloadAndMissingRemaining() {
        HostAccount.getJson = { _, _ -> """{"plan":"lite","remaining_tokens":42}""" }
        assertEquals(HostUsage("lite", 42L), HostAccount.fetchUsage("token"))

        HostAccount.getJson = { _, _ -> """{"data":{"plan":{"id":"pro"}}}""" }
        assertEquals(HostUsage("pro", -1L), HostAccount.fetchUsage("token"))

        HostAccount.getJson = { _, _ -> """{"data":{}}""" }
        assertEquals(HostUsage("", -1L), HostAccount.fetchUsage("token"))
    }

    @Test
    fun fetchUsageReturnsNullOnTransportFailureOrInvalidPayload() {
        var called = false
        HostAccount.getJson = { _, _ -> called = true; null }
        assertNull(HostAccount.fetchUsage("token"))
        assertTrue(called)

        HostAccount.getJson = { _, _ -> "<html>gateway error</html>" }
        assertNull(HostAccount.fetchUsage("token"))

        var blankCalled = false
        HostAccount.getJson = { _, _ -> blankCalled = true; null }
        assertNull(HostAccount.fetchUsage(""))
        assertFalse(blankCalled)
    }
}
