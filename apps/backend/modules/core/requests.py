"""Validación común de lo que llega en las peticiones, para responder 400 y no 500."""

import re

from rest_framework.exceptions import ParseError, ValidationError
from rest_framework.parsers import JSONParser

MAX_ID = 2**62


class ObjectJSONParser(JSONParser):
    """Toda la API recibe objetos JSON: una lista o un texto suelto se rechazan antes de llegar a la vista."""

    def parse(self, stream, media_type=None, parser_context=None):
        data = super().parse(stream, media_type, parser_context)
        if not isinstance(data, dict):
            raise ParseError("El cuerpo debe ser un objeto JSON.")
        return data


def currency_code(value: str) -> str:
    """Código de moneda en mayúsculas. «usd» y «USD» no deben ser dos monedas: con la primera no hay tipo de cambio."""
    code = value.strip().upper()
    if not re.fullmatch(r"[A-Z]{3}", code):
        raise ValidationError("Usa el código de tres letras, por ejemplo USD o MXN.")
    return code


def as_id(value, field: str) -> int | None:
    """Identificador entero de un parámetro o del cuerpo. None si no viene; 400 si no es un id."""
    if value is None or value == "":
        return None
    text = str(value)
    if (
        isinstance(value, bool)
        or not (text.isascii() and text.isdecimal())
        or len(text) > 19
        or int(text) > MAX_ID
    ):
        raise ValidationError({field: "Identificador inválido."})
    return int(text)
