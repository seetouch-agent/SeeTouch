package com.seetouch.fixture;

import android.app.Activity;
import android.content.Intent;
import android.os.Bundle;
import android.widget.Button;
import android.widget.LinearLayout;
import android.widget.TextView;

/** A counted, harmless native gesture target in the separate test APK. */
public class PendingConfirmationFixtureActivity extends Activity {
    private int clicks;
    @Override public void onCreate(Bundle state) { super.onCreate(state); render(); }
    @Override public void onNewIntent(Intent intent) { super.onNewIntent(intent); render(); }
    private void render() {
        clicks = 0;
        LinearLayout content = new LinearLayout(this);
        content.setOrientation(LinearLayout.VERTICAL);
        content.setPadding(40, 180, 40, 40);
        TextView count = new TextView(this);
        count.setText("Native click count: 0");
        count.setTextSize(22);
        content.addView(count);
        Button target = new Button(this);
        target.setText("Fixture action");
        target.setContentDescription("Native pending fixture target");
        target.setOnClickListener(view -> { clicks++; count.setText("Native click count: " + clicks); });
        content.addView(target);
        setContentView(content);
    }
}
