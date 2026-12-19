package com.seetouch.app.device

/** A bounded snapshot of the same traversal that supplied the model's legacy rows. */
internal class BiliResultNode(
    val id: String, val childCount: Int, val childIndex: Int, val visible: Boolean,
    val clickable: Boolean, val trusted: Boolean, val text: String = "",
    val forward: Boolean = false, val backward: Boolean = false, val collectionRow: Int? = null,
    val spokenTitle: String = "",
) {
    val children = mutableListOf<BiliResultNode>()
    var outputRow: Int? = null
    fun subtree(): Sequence<BiliResultNode> = sequence {
        yield(this@BiliResultNode)
        for (child in children) yieldAll(child.subtree())
    }
}

internal data class BiliResultLabel(val role: String, val title: String, val listStart: Boolean)

internal object BiliResultCards {
    const val PACKAGE = "tv.danmaku.bili"
    private val externalActions = setOf("external_link", "download_button", "ad_button", "landing_page", "download_area")
    val externalCta = setOf("立即下载", "下载应用", "跳转外部", "访问网站", "立即安装", "去购买", "立即购买")

    fun spokenTitle(description: CharSequence?): String {
        if (description == null || description.length !in 6..4110) return ""
        val prefix = listOf("互动视频，", "视频，").firstOrNull { description.startsWith(it) } ?: return ""
        val suffix = listOf("，展开", "，收起").firstOrNull { description.endsWith(it) } ?: return ""
        if (description.length <= prefix.length + suffix.length) return ""
        val title = description.subSequence(prefix.length, description.length - suffix.length).toString()
        return title.takeIf { it.length in 1..4096 && it.isNotBlank() } ?: ""
    }

    fun labels(root: BiliResultNode): Map<Int, BiliResultLabel> {
        val tree = root.subtree().toList()
        if (tree.any { !it.trusted }) return emptyMap()
        if (tree.none { it.visible && it.id in setOf("result_container", "search_nested_container") })
            return detail(tree)
        val containers = tree.filter { it.id == "result_container" && it.visible }
        // The default Android accessibility tree elides non-important layout wrappers.
        // Bilibili's outer list then becomes a direct child of the active search tab.
        val compact = containers.isEmpty()
        val hosts = if (compact) tree.filter { it.id == "search_nested_container" && it.visible } else containers
        val list = hosts.flatMap { h -> h.children.filter { it.id == "recycler_view" && it.visible } }
            .singleOrNull() ?: return emptyMap()
        val first = list.children.firstOrNull() ?: return emptyMap()
        val ancestorCanGoBack = tree.any { it.backward && it.id in setOf("search_nested_container", "search_result_layout") }
        var atStart = first.visible && first.childIndex == 0 && !ancestorCanGoBack && !list.backward &&
            (first.collectionRow == 0 || (first.collectionRow == null && list.forward))
        val result = mutableMapOf<Int, BiliResultLabel>()
        for ((pos, card) in list.children.withIndex()) {
            if (pos != card.childIndex) atStart = false
            if (!card.visible) { atStart = false; continue }
            val all = card.subtree().toList()
            if (all.any { it.children.size != it.childCount }) { atStart = false; continue }
            // A search_sub_card is an attachment to the result, not its primary action.
            // Shopping links in that attachment do not turn its parent video into a shop link.
            val visible = card.children.filter { it.id != "search_sub_card" }
                .flatMap { it.subtree().toList() }.filter { it.visible } + card
            val tagged = classify(card, visible, compact)
            for ((title, role) in tagged) {
                val row = title.outputRow ?: continue
                if (title.text.isNotBlank()) result[row] = BiliResultLabel(role, title.text, atStart && role == "video")
            }
            // A preceding unclassified item may itself be the first video. Only positively
            // identified non-video sections can be skipped when asserting the first result.
            if (tagged.any { it.second == "video" } || (tagged.isEmpty() && !external(visible))) atStart = false
        }
        return result
    }

    private fun detail(tree: List<BiliResultNode>): Map<Int, BiliResultLabel> {
        val header = tree.singleOrNull { it.visible && it.clickable && it.spokenTitle.isNotEmpty() } ?: return emptyMap()
        val row = header.outputRow ?: return emptyMap()
        val panel = tree.singleOrNull { it.id == "recycler" && it.visible && header in it.children } ?: return emptyMap()
        if (tree.none { it.id == "tab_title" && it.visible }) return emptyMap()
        val index = panel.children.indexOf(header)
        val author = panel.children.take(index).any { item ->
            item.visible && item.subtree().any { it.visible && it.clickable && it.id == "author_layout" }
        }
        val stats = panel.children.drop(index + 1).any { item ->
            val ids = item.subtree().filter { it.visible }.map { it.id }.toSet()
            item.visible && "time" in ids && "online" in ids && ids.any { it in setOf("danmakus", "plays", "views") }
        }
        if (!author || !stats) return emptyMap()
        // Compact trees expose only the clickable spoken header; the full tree also
        // exposes the TextView and its expand/collapse arrow as direct children.
        if (header.children.isNotEmpty() && header.children.filter { it.visible }.map { it.id }.toSet() != setOf("title", "arrow"))
            return emptyMap()
        return mapOf(row to BiliResultLabel("detail", header.spokenTitle, false))
    }

    private fun external(nodes: List<BiliResultNode>) =
        nodes.any { it.id in externalActions || (it.id != "title" && it.text in externalCta) }

    private fun classify(card: BiliResultNode, nodes: List<BiliResultNode>, compact: Boolean): List<Pair<BiliResultNode, String>> {
        if (external(nodes)) return emptyList()
        val children = card.children.filter { it.visible }
        val group = children.singleOrNull { it.id == "video_layout" }
        val account = children.singleOrNull { it.id == "user_info" }
        if (account != null || group != null) {
            if (account == null || account.subtree().none { it.visible && it.id == "up_title" })
                return emptyList()
            val shelf = group ?: if (compact) card else return emptyList()
            val carousel = shelf.children.singleOrNull { it.visible && it.id == "recycler_view" } ?: return emptyList()
            return carousel.children.filter { it.visible && it.clickable }.mapNotNull { tile ->
                tile.children.singleOrNull { it.visible && it.id == "title" && it.outputRow != null }?.let { it to "nested" }
            }
        }
        if (!card.clickable || (!compact && children.none { it.id == "cover" })) return emptyList()
        val title = children.singleOrNull { it.id == "title" && it.outputRow != null } ?: return emptyList()
        if (nodes.any { it.id == "live_badge" || it.id == "live_badge_title" }) return listOf(title to "live")
        if (compact && (children.none { it.id == "upuser" || it.id == "upper" } ||
                        children.none { it.id == "duration" || it.id == "danmakus_num" })) return emptyList()
        if (children.none { it.id == "play_num" } || nodes.none { it.id in setOf("upper", "upuser", "duration", "danmakus_num") })
            return emptyList()
        return listOf(title to "video")
    }
}
