package research.vector.index;

import research.vector.distance.QueryDistances;
import research.vector.search.QueryWorkspace;
import research.vector.search.SearchOptions;
import research.vector.search.SearchResult;

public interface VectorIndex {
    SearchResult search(QueryDistances query, SearchOptions options, QueryWorkspace workspace);
}
