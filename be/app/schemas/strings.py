from pydantic_core import PydanticCustomError


def trim(value: object) -> object:
    if not isinstance(value, str):
        return value
    if "\x00" in value or any("\ud800" <= char <= "\udfff" for char in value):
        raise PydanticCustomError("invalid_value", "Строка содержит недопустимый символ")
    return value.strip()


def required_text(value: object) -> object:
    if value is None:
        raise PydanticCustomError("missing", "Обязательное поле")
    value = trim(value)
    if value == "":
        raise PydanticCustomError("blank", "Заполните поле")
    return value


def optional_text(value: object) -> object:
    value = trim(value)
    return None if value == "" else value
