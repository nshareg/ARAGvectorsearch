package research.vector.storage;

public record Metadata(int category, int tenant, int year, int filterRank) {
    public Metadata {
        if (filterRank < 0) {
            throw new IllegalArgumentException("filterRank must be nonnegative");
        }
    }
}
