package research.vector.search;

import java.util.Objects;
import research.vector.storage.MetadataFilter;

/** immutable budgets for the product's four HNSW search modes. */
public record SearchOptions(
        int k,
        FilterMode filterMode,
        MetadataFilter filter,
        int efSearch,
        int postCandidates,
        boolean instrumentation,
        int maxBaseDistances) {
    public SearchOptions(
            int k,
            FilterMode filterMode,
            MetadataFilter filter,
            int efSearch,
            int postCandidates,
            boolean instrumentation) {
        this(k, filterMode, filter, efSearch, postCandidates, instrumentation, 0);
    }

    public SearchOptions {
        Objects.requireNonNull(filterMode);
        if (k < 0 || efSearch < 0 || postCandidates < 0) {
            throw new IllegalArgumentException("Negative search parameter");
        }
        if ((filterMode == FilterMode.NONE) != (filter == null)) {
            throw new IllegalArgumentException(
                    "NONE requires no predicate; filtered modes require a predicate");
        }
        if (filterMode == FilterMode.POST) {
            if (postCandidates < k || postCandidates > efSearch || efSearch < 1) {
                throw new IllegalArgumentException(
                        "POST requires k <= L <= efSearch and efSearch > 0");
            }
        } else if (postCandidates != 0) {
            throw new IllegalArgumentException("Only POST accepts postCandidates");
        }
        if (filterMode == FilterMode.PRE && efSearch != 0 && efSearch < Math.max(1, k)) {
            throw new IllegalArgumentException("PRE requires efSearch >= max(1,k) for HNSW");
        }
        if (filterMode == FilterMode.TRAVERSAL) {
            if (efSearch < Math.max(1, k) || maxBaseDistances < 1) {
                throw new IllegalArgumentException(
                        "TRAVERSAL requires efSearch >= max(1,k) and maxBaseDistances > 0");
            }
        } else if (maxBaseDistances != 0) {
            throw new IllegalArgumentException("Only TRAVERSAL accepts maxBaseDistances");
        }
    }

    public static SearchOptions hnsw(int k, int efSearch) {
        return new SearchOptions(k, FilterMode.NONE, null, efSearch, 0, false);
    }

    /** the original graph's validation guard requires a zero IVF probe budget. */
    public int nprobe() {
        return 0;
    }

    public static SearchOptions hnswPre(int k, int efSearch, MetadataFilter filter) {
        if (efSearch < Math.max(1, k)) {
            throw new IllegalArgumentException("HNSW PRE requires efSearch >= max(1,k)");
        }
        return new SearchOptions(k, FilterMode.PRE, filter, efSearch, 0, false);
    }

    public static SearchOptions post(
            int k, int efSearch, int candidates, MetadataFilter filter) {
        return new SearchOptions(k, FilterMode.POST, filter, efSearch, candidates, false);
    }

    public static SearchOptions traversal(
            int k, int efSearch, int maxBaseDistances, MetadataFilter filter) {
        return new SearchOptions(
                k, FilterMode.TRAVERSAL, filter, efSearch, 0, false, maxBaseDistances);
    }
}
