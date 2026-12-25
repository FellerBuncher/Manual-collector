package io.github.fellerbuncher.windsock;

import android.annotation.SuppressLint;
import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;
import android.content.pm.PackageInstaller;
import android.widget.Toast;

/** Android reports here: first to have the user confirm, later only when it failed. */
public class InstallReceiver extends BroadcastReceiver {

    @Override
    @SuppressWarnings("deprecation")
    @SuppressLint("UnsafeIntentLaunch") // not exported: only the system sends this
    public void onReceive(Context context, Intent intent) {
        if (!intent.getBooleanExtra("asked", false)) {
            return; // a quiet attempt; the Install button stays for next time
        }
        int status = intent.getIntExtra(PackageInstaller.EXTRA_STATUS, PackageInstaller.STATUS_FAILURE);
        if (status == PackageInstaller.STATUS_PENDING_USER_ACTION) {
            Intent confirm = intent.getParcelableExtra(Intent.EXTRA_INTENT);
            if (confirm != null) {
                context.startActivity(confirm.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK));
            }
        } else if (status == PackageInstaller.STATUS_FAILURE_CONFLICT
                || status == PackageInstaller.STATUS_FAILURE_INCOMPATIBLE) {
            Toast.makeText(context, "This update has a different signature. Uninstall Windsock, then install the new version.",
                    Toast.LENGTH_LONG).show();
        } else if (status != PackageInstaller.STATUS_SUCCESS) {
            Toast.makeText(context, "The update was not installed.", Toast.LENGTH_LONG).show();
        }
    }
}
