package com.seetouch.app.ui

data class ImageViewport(val left: Float, val top: Float, val width: Float, val height: Float) {
    fun point(x: Float, y: Float): Pair<Float, Float> =
        (left + x.coerceIn(0f, 1000f) * width / 1000f) to
            (top + y.coerceIn(0f, 1000f) * height / 1000f)
}

/** Shared geometry of screenshots and their action markers after rotation/resizing. */
object ScreenshotViewport {
    fun fit(imageWidth: Int, imageHeight: Int, viewWidth: Int, viewHeight: Int): ImageViewport {
        require(imageWidth > 0 && imageHeight > 0 && viewWidth >= 0 && viewHeight >= 0)
        val scale = minOf(viewWidth.toDouble() / imageWidth, viewHeight.toDouble() / imageHeight)
        val width = (imageWidth * scale).coerceAtMost(viewWidth.toDouble()).toFloat()
        val height = (imageHeight * scale).coerceAtMost(viewHeight.toDouble()).toFloat()
        return ImageViewport((viewWidth - width) / 2, (viewHeight - height) / 2, width, height)
    }
}
