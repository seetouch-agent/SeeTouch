package com.seetouch.app.ui

import org.junit.Assert.*
import org.junit.Test

class ScreenshotViewportTest {
    @Test fun portraitAndLandscapeResolutionsKeepMarkerAtImageCenterAndInsideFittedBounds() {
        for ((width, height) in listOf(720 to 1280, 1080 to 1920, 1440 to 2560, 1920 to 1080)) {
            for ((viewWidth, viewHeight) in listOf(400 to 800, 800 to 400)) {
                val frame = ScreenshotViewport.fit(width, height, viewWidth, viewHeight)
                val center = frame.point(500f, 500f)
                assertEquals(viewWidth / 2f, center.first, 0.01f)
                assertEquals(viewHeight / 2f, center.second, 0.01f)
                assertEquals(width.toFloat() / height, frame.width / frame.height, 0.001f)
                val topLeft = frame.point(-100f, -100f)
                val bottomRight = frame.point(1100f, 1100f)
                assertTrue(topLeft.first >= 0 && topLeft.second >= 0)
                assertTrue(bottomRight.first <= viewWidth + 0.01f && bottomRight.second <= viewHeight + 0.01f)
            }
        }
    }

    @Test fun orientationChangeRecalculatesTheActualLetterboxedImage() {
        val portrait = ScreenshotViewport.fit(1080, 1920, 400, 800)
        val landscape = ScreenshotViewport.fit(1080, 1920, 800, 400)
        assertEquals(400f, portrait.width, 0.01f)
        assertEquals(225f, landscape.width, 0.01f)
        assertEquals(287.5f, landscape.left, 0.01f)
        assertEquals(0f, landscape.top, 0.01f)
    }

    @Test fun invalidImageDimensionsAreRejectedRatherThanProducingNaNMarkers() {
        assertThrows(IllegalArgumentException::class.java) { ScreenshotViewport.fit(0, 1920, 400, 800) }
    }
}
