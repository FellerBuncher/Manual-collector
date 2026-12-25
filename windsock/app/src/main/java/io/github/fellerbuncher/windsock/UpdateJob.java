package io.github.fellerbuncher.windsock;

import android.app.job.JobInfo;
import android.app.job.JobParameters;
import android.app.job.JobScheduler;
import android.app.job.JobService;
import android.content.ComponentName;
import android.content.Context;

import java.io.IOException;

/** Looks for updates twice a day, also when the app is closed. Never installs while the app is on screen. */
public class UpdateJob extends JobService {

    private static final int ID = 1;

    static void schedule(Context context) {
        JobScheduler jobs = context.getSystemService(JobScheduler.class);
        if (jobs.getPendingJob(ID) == null) {
            jobs.schedule(new JobInfo.Builder(ID, new ComponentName(context, UpdateJob.class))
                    .setRequiredNetworkType(JobInfo.NETWORK_TYPE_ANY).setPeriodic(12 * 3600_000L).setPersisted(true).build());
        }
    }

    @Override
    public boolean onStartJob(JobParameters job) {
        new Thread(() -> {
            Updater.check(this, false, (state, version) -> { });
            if (!MainActivity.visible && Updater.silent(this)) {
                try {
                    Updater.install(this, false);
                } catch (IOException | RuntimeException e) {
                    // The next run tries again.
                }
            }
            jobFinished(job, false);
        }).start();
        return true;
    }

    @Override
    public boolean onStopJob(JobParameters job) {
        return false;
    }
}
