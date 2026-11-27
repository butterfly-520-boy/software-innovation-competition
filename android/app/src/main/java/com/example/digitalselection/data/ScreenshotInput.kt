package com.example.digitalselection.data

import java.io.ByteArrayOutputStream
import java.io.InputStream

/** Android 8+ compatible bounded read; one extra byte lets the caller detect oversize input. */
fun readScreenshotBytes(input: InputStream,limit: Int=10_485_760): ByteArray {
    require(limit>=0 && limit<Int.MAX_VALUE)
    val output=ByteArrayOutputStream();val buffer=ByteArray(16_384);var remaining=limit+1
    while(remaining>0) {
        val count=input.read(buffer,0,minOf(buffer.size,remaining))
        if(count<0) break
        if(count==0) { val one=input.read();if(one<0)break;output.write(one);remaining-- }
        else { output.write(buffer,0,count);remaining-=count }
    }
    return output.toByteArray()
}
