package com.seetouch.app.device

import org.junit.Assert.*
import org.junit.Test

class BiliWindowTrailTest {
    @Test fun listThenOneDetailDuplicatesAreOneTransition() {
        val trail = BiliWindowTrail()
        trail.observe(31, "SearchActivity")
        val start = trail.marker(31, 1, 5)
        trail.observe(34)
        trail.observe(34, "DetailActivity")
        trail.observe(34, "DetailActivity")
        assertTrue(trail.isActivity(34, "DetailActivity"))
        val end = trail.marker(34, 1, 5)
        assertEquals(start[0], end[0])
        assertEquals(start[1], end[1])
        assertEquals(start[2].toLong() + 1, end[2].toLong())
    }

    @Test fun foreignExcursionSecondDetailOrReusedWindowAreVisible() {
        val trail = BiliWindowTrail()
        val start = trail.marker(21, 1, 5)
        trail.observe(22, "DetailActivity")
        trail.observe(23, "DetailActivity")
        assertEquals(start[2].toLong() + 2, trail.marker(23, 1, 5)[2].toLong())
        trail.leave()
        assertFalse(trail.isActivity(23, "DetailActivity"))
        val back = trail.marker(23, 1, 5)
        assertNotEquals(start[1], back[1])
        trail.observe(23, "SearchActivity")
        trail.observe(23, "DetailActivity")
        assertTrue(trail.isActivity(23, "DetailActivity"))
        assertEquals(back[2].toLong() + 1, trail.marker(23, 1, 5)[2].toLong())
    }

    @Test fun pausedOrRestartedScopeCannotMatchAnEarlierClick() {
        val trail = BiliWindowTrail()
        val before = trail.marker(21, 1, 7)[0]
        assertNotEquals(before, trail.marker(21, 1, 8)[0])
        assertNotEquals(before, trail.marker(21, 2, 7)[0])
        trail.rebind()
        assertNotEquals(before, trail.marker(21, 1, 7)[0])
    }
}
