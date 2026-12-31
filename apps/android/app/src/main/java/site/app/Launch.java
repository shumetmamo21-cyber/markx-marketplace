package site.app;

import android.net.Uri;
import com.google.androidbrowserhelper.trusted.LauncherActivity;

/** Opens the site in the app's own window, at its first page or at the link that was pressed. */
public class Launch extends LauncherActivity {
    @Override
    protected Uri getLaunchingUrl() {
        // The page learns with it that it is in the app, and takes it out of its address again.
        return super.getLaunchingUrl().buildUpon().appendQueryParameter("app", "1").build();
    }
}
