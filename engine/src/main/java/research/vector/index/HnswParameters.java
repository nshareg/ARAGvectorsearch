package research.vector.index;

public record HnswParameters(int m, int efConstruction, long seed) {
    private static final int DEFAULT_M = 16;
    private static final int DEFAULT_EF_CONSTRUCTION = 200;

    public HnswParameters {
        if (m < 2 || m > (Integer.MAX_VALUE - 1) / 2 || efConstruction < m) {
            throw new IllegalArgumentException(
                    "M >= 2, 2*M fits an array, efConstruction >= M required");
        }
    }

    public static HnswParameters defaults(long seed) {
        return new HnswParameters(DEFAULT_M, DEFAULT_EF_CONSTRUCTION, seed);
    }
}
