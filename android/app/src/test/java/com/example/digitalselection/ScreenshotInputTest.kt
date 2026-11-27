package com.example.digitalselection

import com.example.digitalselection.data.readScreenshotBytes
import java.io.ByteArrayInputStream
import org.junit.Assert.*
import org.junit.Test

class ScreenshotInputTest {
    @Test fun selectedImageBytesArePreserved() {
        val bytes=ByteArray(31) { it.toByte() }
        assertArrayEquals(bytes,readScreenshotBytes(ByteArrayInputStream(bytes),64))
    }
    @Test fun largeStreamsAreNotReadBeyondTheLimitSentinel() {
        val stream=ByteArrayInputStream(ByteArray(100))
        assertEquals(9,readScreenshotBytes(stream,8).size)
        assertEquals(91,stream.available())
    }
}
