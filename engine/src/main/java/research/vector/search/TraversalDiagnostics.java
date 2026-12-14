package research.vector.search;

/** mandatory traversal outcome, available even with optional instrumentation disabled. */
public record TraversalDiagnostics(
        String policy,
        String terminationReason,
        boolean budgetExhausted,
        int baseDistances) {}
