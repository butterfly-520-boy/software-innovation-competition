package com.example.digitalselection.ui

import android.graphics.Bitmap
import android.graphics.BitmapFactory
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.key
import androidx.compose.runtime.produceState
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext

internal data class PreviewBitmap(val bitmap: Bitmap? = null, val loading: Boolean = false)

private fun decodeBoundedPreview(raw: ByteArray, maxEdge: Int, maxPixels: Long): Bitmap? {
    if (raw.isEmpty() || raw.size > PreviewMaxInputBytes) return null
    val bounds = BitmapFactory.Options().apply { inJustDecodeBounds = true }
    BitmapFactory.decodeByteArray(raw,0,raw.size,bounds)
    val sample = previewSampleSize(bounds.outWidth,bounds.outHeight,maxEdge,maxPixels) ?: return null
    val options = BitmapFactory.Options().apply {
        inSampleSize = sample
        inPreferredConfig = Bitmap.Config.ARGB_8888
    }
    val result = BitmapFactory.decodeByteArray(raw,0,raw.size,options) ?: return null
    if (result.width>maxEdge || result.height>maxEdge || result.width.toLong()*result.height>maxPixels) {
        result.recycle()
        return null
    }
    return result
}

/** Isolate preview work by bytes and render budget. Do not upload, modify or replace the source bytes. */
@Composable
internal fun rememberBoundedPreview(raw: ByteArray?, maxEdge: Int = 2400, maxPixels: Long = 2_400_000): PreviewBitmap =
    key(raw, maxEdge, maxPixels) {
        val preview by produceState(PreviewBitmap(loading=raw!=null), raw, maxEdge, maxPixels) {
            val decoded = raw?.let {
                withContext(Dispatchers.IO) { runCatching { decodeBoundedPreview(it,maxEdge,maxPixels) }.getOrNull() }
            }
            value = PreviewBitmap(decoded, loading=false)
        }
        preview
    }
