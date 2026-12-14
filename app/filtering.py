"""compile scalar metadata predicates, independently of HNSW traversal policy."""
from app.validation import ValidationError, scalar

OPERATORS = {"eq", "ne", "in", "range", "gt", "gte", "lt", "lte", "exists"}
MAX_CONDITIONS = 64
MAX_DEPTH = 8


def same_value(left, right):
    if type(left) is bool or type(right) is bool:
        return type(left) is type(right) and left == right
    return left == right


def is_number(value):
    return type(value) in (int, float)


def compile_filter(expression):
    count = [0]

    def compile_node(node, depth):
        count[0] += 1
        if depth > MAX_DEPTH or count[0] > MAX_CONDITIONS or not isinstance(node, dict):
            raise ValidationError("Filter is invalid or exceeds 64 nodes / 8 levels.")
        if "conditions" in node:
            children = node["conditions"]
            operator = node.get("op", "and")
            if operator not in ("and", "or") or not isinstance(children, list) or not children:
                raise ValidationError("Filter groups require AND/OR and at least one condition.")
            predicates = [compile_node(child, depth + 1) for child in children]
            reducer = all if operator == "and" else any
            return lambda metadata: reducer(predicate(metadata) for predicate in predicates)
        return compile_condition(node)

    return compile_node(expression, 0)


def compile_condition(node):
    field = node.get("field")
    operator = node.get("op")
    value = node.get("value")
    if not isinstance(field, str) or not field or operator not in OPERATORS:
        raise ValidationError("Each condition needs a metadata field and a supported operator.")
    validate_operand(operator, value)

    def matches(metadata):
        if operator == "exists":
            return (field in metadata) == value
        if field not in metadata:
            return False
        actual = metadata[field]
        if operator == "eq":
            return same_value(actual, value)
        if operator == "ne":
            return not same_value(actual, value)
        if operator == "in":
            return any(same_value(actual, accepted) for accepted in value)
        if not is_number(actual):
            return False
        if operator == "range":
            return value[0] <= actual <= value[1]
        if operator == "gt":
            return actual > value
        if operator == "gte":
            return actual >= value
        if operator == "lt":
            return actual < value
        return actual <= value

    return matches


def validate_operand(operator, value):
    if operator == "in":
        if not isinstance(value, list) or not 1 <= len(value) <= 256 or not all(map(scalar, value)):
            raise ValidationError("IN requires an array of 1–256 scalar values.")
    elif operator == "range":
        if not isinstance(value, list) or len(value) != 2 or not all(map(is_number, value)):
            raise ValidationError("Range requires two numeric endpoints.")
        if not all(map(scalar, value)) or value[0] > value[1]:
            raise ValidationError("Range endpoints must be finite and ordered.")
    elif operator == "exists":
        if type(value) is not bool:
            raise ValidationError("EXISTS requires true or false.")
    elif operator in ("gt", "gte", "lt", "lte"):
        if not is_number(value) or not scalar(value):
            raise ValidationError("Numeric comparisons require a finite number.")
    elif not scalar(value):
        raise ValidationError("Equality requires a scalar value.")
