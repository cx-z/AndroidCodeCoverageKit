package coverage.fixture;

public final class NeverLoaded {
    public static int untouched() { return 987; } // GOLD:neverLoaded
}
