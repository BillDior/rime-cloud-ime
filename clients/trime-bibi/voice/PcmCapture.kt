// SPDX-License-Identifier: GPL-3.0-or-later
package com.osfans.trime.link

import android.annotation.SuppressLint
import android.media.AudioFormat
import android.media.AudioRecord
import android.media.MediaRecorder
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.isActive
import kotlinx.coroutines.launch
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import kotlinx.coroutines.withContext

/** Shared capture for AIDL and standalone. Release drains the last read before commit.
 * Cancellation never commits. A new session waits for the old native handle to close. */
internal class PcmCapture(
    private val frame: (ByteArray) -> Unit,
    private val started: () -> Unit,
    private val finished: (Boolean) -> Unit
) {
    private companion object { val microphone = Mutex() }
    @Volatile private var stopping = false
    private var job: Job? = null

    fun stop() { stopping = true }
    fun cancel() { stopping = true; job?.cancel() }

    @SuppressLint("MissingPermission")
    private fun open(): AudioRecord? {
        val channel = AudioFormat.CHANNEL_IN_MONO
        val format = AudioFormat.ENCODING_PCM_16BIT
        val size = maxOf(6400, AudioRecord.getMinBufferSize(16000, channel, format))
        for (source in listOf(MediaRecorder.AudioSource.VOICE_RECOGNITION, MediaRecorder.AudioSource.MIC)) {
            val rec = runCatching { AudioRecord(source, 16000, channel, format, size) }.getOrNull() ?: continue
            if (runCatching {
                    rec.startRecording()
                    rec.recordingState == AudioRecord.RECORDSTATE_RECORDING
                }.getOrDefault(false)) return rec
            rec.release()
        }
        return null
    }

    fun start(scope: CoroutineScope) {
        job = scope.launch(Dispatchers.IO) {
            var ok = false
            microphone.withLock {
                if (stopping || !isActive) return@withLock
                val rec = open() ?: return@withLock
                try {
                    var first = true
                    while (isActive && !stopping) {
                        val bytes = ByteArray(640)
                        val n = rec.read(bytes, 0, bytes.size)
                        if (n <= 0) break
                        if (first) {
                            first = false
                            withContext(Dispatchers.Main) { started() }
                        }
                        if (isActive) frame(if (n == bytes.size) bytes else bytes.copyOf(n))
                    }
                    ok = stopping
                } catch (_: Exception) {
                    ok = false
                } finally {
                    runCatching { rec.stop() }
                    rec.release()
                }
            }
            if (isActive) withContext(Dispatchers.Main) { finished(ok) }
        }
    }
}
