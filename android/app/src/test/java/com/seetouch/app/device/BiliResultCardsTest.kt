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

    @Test fun defaultServicePrunesLayoutWrappersButRetainsActualOuterRowsAndMembership() {
        val tile = node("", node("play_num"), node("duration"), title(58), click = true)
        val account = node("", node("user_info", node("up_title")), node("recycler_view", tile), row = 0)
        val live = node("", node("live_badge_title"), title(79), node("play_num"), click = true, index = 1, row = 1)
        fun promoted(index: Int) = node("ad_tint_frame", title(88), node("upper"), node("play_num"), node("danmakus_num"),
            node("search_sub_card", node("download_button")), click = true, index = index, row = index)
        fun search(vararg cards: BiliResultNode) = node("search_nested_container", node("recycler_view", *cards, forward = true))
        val result = BiliResultCards.labels(search(account, live, promoted(2)))
        assertEquals(mapOf(58 to "nested", 79 to "live", 88 to "video"), result.mapValues { it.value.role })
        assertEquals(listOf(88), result.filterValues { it.listStart }.keys.toList())
        val regular = node("", title(31), node("upuser"), node("duration"), node("play_num"), click = true, row = 0)
        assertTrue(BiliResultCards.labels(search(regular, promoted(1))).getValue(31).listStart)
        assertFalse(BiliResultCards.labels(search(regular, promoted(1))).getValue(88).listStart)
        assertTrue(BiliResultCards.labels(node("recycler_view", regular)).isEmpty())
        val incomplete = node("", title(1), node("upuser"), node("play_num"), click = true, row = 0)
        assertFalse(BiliResultCards.labels(search(incomplete, promoted(1))).getValue(88).listStart)
        assertTrue(BiliResultCards.labels(node("", search(regular), search(promoted(0)))).isEmpty())
    }

    @Test fun spokenMainTitlePreservesFullPunctuationAndExcludesOtherDetailTitles() {
        val text = "带，分隔、引号“GPU”与句号。"
        val header = BiliResultNode("",0,0,true,true,true, spokenTitle = BiliResultCards.spokenTitle("互动视频，${text}，展开"))
        header.outputRow = 16
        val author = node("", node("author_layout", click = true))
        val stats = node("", node("time"), node("danmakus"), node("online"))
        fun page(vararg extras: BiliResultNode) = node("", node("tab_title"), node("recycler", author, *extras, stats))
        val result = BiliResultCards.labels(page(header, node("ad_tint_frame", title(2)), node("recommand", title(9))))
        assertEquals(mapOf(16 to BiliResultLabel("detail", text, false)), result)
        assertEquals(text, BiliResultCards.spokenTitle("互动视频，${text}，收起"))
        assertEquals("", BiliResultCards.spokenTitle("推荐，${text}，展开"))
        assertEquals("", BiliResultCards.spokenTitle("互动视频，展开"))
        assertTrue(BiliResultCards.labels(page(header, header)).isEmpty())
        assertTrue(BiliResultCards.labels(page(node("recommand", header))).isEmpty())
        assertTrue(BiliResultCards.labels(node("", node("tab_title"), node("recycler", header, author, stats))).isEmpty())
        assertTrue(BiliResultCards.labels(page(header, node("search_nested_container"))).isEmpty())
        assertTrue(BiliResultCards.labels(node("", header, title(1))).isEmpty())
        assertTrue(BiliResultCards.labels(page(header, node("", trusted=false))).isEmpty())
    }
}
