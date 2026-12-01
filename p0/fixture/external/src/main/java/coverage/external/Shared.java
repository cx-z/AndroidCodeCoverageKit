package coverage.external;

public final class Shared {
    public static int pathA() { return 41; } // GOLD:externalA
    public static int pathB() { return 42; } // GOLD:externalB
}
