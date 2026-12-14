package research.vector.storage;

import java.util.Objects;

/** predicates read primitive columns directly, with no per-row metadata allocation. */
@FunctionalInterface
public interface MetadataFilter {
    boolean test(MetadataTable metadata, int id);

    static MetadataFilter rankBelow(int count) {
        if (count < 0) {
            throw new IllegalArgumentException("count must be nonnegative");
        }
        return (table, id) -> table.filterRank(id) < count;
    }

    default MetadataFilter and(MetadataFilter other) {
        Objects.requireNonNull(other);
        return (table, id) -> test(table, id) && other.test(table, id);
    }
}
