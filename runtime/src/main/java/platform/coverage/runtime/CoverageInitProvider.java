package platform.coverage.runtime;

import android.app.Application;
import android.content.ContentProvider;
import android.content.ContentValues;
import android.database.Cursor;
import android.net.Uri;

/** Coverage-only AAR initialization, before normal Activity startup. No exported data. */
public final class CoverageInitProvider extends ContentProvider {
    @Override public boolean onCreate() {
        if (getContext() != null && getContext().getApplicationContext() instanceof Application)
            CoverageRuntime.install((Application)getContext().getApplicationContext());
        return true;
    }
    @Override public Cursor query(Uri uri, String[] projection, String selection, String[] args, String sort) { return null; }
    @Override public String getType(Uri uri) { return null; }
    @Override public Uri insert(Uri uri, ContentValues values) { return null; }
    @Override public int delete(Uri uri, String selection, String[] args) { return 0; }
    @Override public int update(Uri uri, ContentValues values, String selection, String[] args) { return 0; }
}
