package io.github.fellerbuncher.windsock;

import android.view.Surface;

/** Turns the position sensor's matrix into the direction the user faces. */
final class Compass {

    private Compass() { }

    /**
     * Degrees from magnetic north. Held flat, it is where the top of the screen points, also when the screen is
     * turned; held upright, where the back camera points. The matrix turns device directions into east, north, up.
     */
    static float heading(float[] r, int rotation) {
        float x = rotation == Surface.ROTATION_90 ? 1 : rotation == Surface.ROTATION_270 ? -1 : 0;
        float y = rotation == Surface.ROTATION_0 ? 1 : rotation == Surface.ROTATION_180 ? -1 : 0;
        float up = r[6] * x + r[7] * y;
        float east = r[0] * x + r[1] * y, north = r[3] * x + r[4] * y;
        if (Math.abs(up) > 0.7f) {
            east = -r[2];
            north = -r[5];
        }
        return (float) Math.toDegrees(Math.atan2(east, north));
    }
}
