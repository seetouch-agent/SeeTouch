package com.seetouch.app.device

import org.junit.Assert.*
import org.junit.Test

class BiliResultCardsTest {
    private fun node(id: String, vararg children: BiliResultNode, index: Int = 0, text: String = "",
                     out: Int? = null, click: Boolean = false, forward: Boolean = false, back: Boolean = false,
                     row: Int? = null, count: Int = children.size, trusted: Boolean = true): BiliResultNode =
        BiliResultNode(id, count, index, true, click, trusted, text, forward, back, row).also {
            it.children.addAll(children)
            it.outputRow = out
        }

    private fun page(vararg cards: BiliResultNode, forward: Boolean = true, back: Boolean = false) =
        node("result_container", node("recycler_view", *cards, forward = forward, back = back))

    private fun title(id: Int) = node("title", text = "A title $id", out = id)
    private fun video(index: Int, row: Int? = null) = node("ad_tint_frame", node("cover"), title(88),
        node("ad_tag", node("tag_img")), node("upper"), node("play_num"), click = true, index = index, row = row)

    @Test fun sameResourceIdInAccountLiveAndMainCardGetsThreeDistinctRoles() {
        val tile = node("", node("cover"), node("play_num"), node("duration"), title(58), click = true)
        val account = node("", node("user_info", node("title_container", node("up_title"))),
            node("video_layout", node("recycler_view", tile)))
        val live = node("", node("cover"), node("live_badge", node("live_badge_title")), title(79),
            node("upuser"), node("bottom_container", node("play_num")), click = true, index = 1)
        val result = BiliResultCards.labels(page(account, live, video(2)))
        assertEquals(mapOf(58 to "nested", 79 to "live", 88 to "video"), result.mapValues { it.value.role })
        assertEquals(listOf(88), result.filterValues { it.listStart }.keys.toList())
    }

    @Test fun requireIndependentTitleAndPositiveListStartEvidence() {
        assertFalse(BiliResultCards.labels(page(video(0), forward = false)).getValue(88).listStart)
        assertFalse(BiliResultCards.labels(page(video(0, 1))).getValue(88).listStart)
        assertTrue(BiliResultCards.labels(page(video(0, 0), forward = false)).getValue(88).listStart)
        assertFalse(BiliResultCards.labels(page(video(0), back = true)).getValue(88).listStart)
        val secondVideo = node("", node("cover"), title(99), node("duration"), node("play_num"),
            click = true, index = 1)
        assertFalse(BiliResultCards.labels(page(video(0), secondVideo)).getValue(99).listStart)
        val placeholder = node("", title(0), click = true)
        assertFalse(BiliResultCards.labels(page(placeholder, video(1))).getValue(88).listStart)
        val ad = node("", node("external_link"), node("cover"), title(1), node("play_num"), node("upper"), click = true)
        val promoted = BiliResultCards.labels(page(ad, video(1)))
        assertFalse(promoted.containsKey(1))
        assertTrue(promoted.getValue(88).listStart)
        assertTrue(BiliResultCards.labels(node("other_list", video(0))).isEmpty())
        assertTrue(BiliResultCards.labels(page(node("", node("cover"), title(9), node("upper"), click = true))).isEmpty())
        assertTrue(BiliResultCards.labels(page(node("", video(0), count = 2))).isEmpty())
        assertTrue(BiliResultCards.labels(page(video(0), node("", trusted = false))).isEmpty())
    }

    @Test fun attachedShoppingLinksPreservePublishedVideoButTheMainExternalActionDoesNot() {
        fun card(extra: BiliResultNode) = node("ad_tint_frame", node("cover"), title(88), node("upper"),
            node("play_num"), extra, click = true)
        val purchase = node("action", text = "去购买")
        val attached = card(node("search_sub_card", node("download_button"), purchase))
        assertEquals("video", BiliResultCards.labels(page(attached)).getValue(88).role)
        assertTrue(BiliResultCards.labels(page(card(purchase))).isEmpty())
        assertTrue(BiliResultCards.labels(page(card(node("external_link")))).isEmpty())
        assertTrue(BiliResultCards.labels(page(node("", title(88), node("download_button"), click = true))).isEmpty())
    }
}
