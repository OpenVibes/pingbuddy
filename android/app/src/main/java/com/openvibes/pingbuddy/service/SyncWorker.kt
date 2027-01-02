package com.openvibes.pingbuddy.service

import android.content.Context
import androidx.work.BackoffPolicy
import androidx.work.Constraints
import androidx.work.CoroutineWorker
import androidx.work.ExistingPeriodicWorkPolicy
import androidx.work.ExistingWorkPolicy
import androidx.work.NetworkType
import androidx.work.OneTimeWorkRequestBuilder
import androidx.work.PeriodicWorkRequestBuilder
import androidx.work.WorkManager
import androidx.work.WorkerParameters
import com.openvibes.pingbuddy.PingBuddyApp
import com.openvibes.pingbuddy.data.ApiError
import java.io.IOException
import java.util.concurrent.TimeUnit

/** The sync every 15 minutes, and the one that waits for a connection after something was done without one. */
class SyncWorker(context: Context, params: WorkerParameters) : CoroutineWorker(context, params) {
    override suspend fun doWork(): Result {
        val app = applicationContext as PingBuddyApp
        app.book.value?.load() ?: return Result.success()
        if (!app.canUse()) return Result.success()
        return try {
            app.syncNow()
            Result.success()
        } catch (e: IOException) {
            // The private network may be off although there is a network: what waits keeps trying.
            val stop = (e as? ApiError)?.let { it.signedOut || it.refused } == true
            if (tags.contains(SOON) && !stop && app.book.value?.waiting?.value?.isNotEmpty() == true) Result.retry() else Result.success()
        }
    }

    companion object {
        private const val EVERY = "pingbuddy-sync"
        private const val SOON = "pingbuddy-send"
        private val network = Constraints.Builder().setRequiredNetworkType(NetworkType.CONNECTED).build()

        fun schedule(context: Context) {
            val request = PeriodicWorkRequestBuilder<SyncWorker>(15, TimeUnit.MINUTES).setConstraints(network).build()
            WorkManager.getInstance(context).enqueueUniquePeriodicWork(EVERY, ExistingPeriodicWorkPolicy.KEEP, request)
        }

        fun soon(context: Context) {
            val request = OneTimeWorkRequestBuilder<SyncWorker>().addTag(SOON).setConstraints(network)
                .setBackoffCriteria(BackoffPolicy.EXPONENTIAL, 30, TimeUnit.SECONDS).build()
            // KEEP: a send that is already waiting for the network must not start its pauses anew with every tap.
            WorkManager.getInstance(context).enqueueUniqueWork(SOON, ExistingWorkPolicy.KEEP, request)
        }

        fun cancel(context: Context) {
            WorkManager.getInstance(context).cancelUniqueWork(EVERY)
            WorkManager.getInstance(context).cancelUniqueWork(SOON)
        }
    }
}
