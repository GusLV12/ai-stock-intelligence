"""Formato `exacto` para `dumpdata` y `loaddata`: JSONL que conserva los microsegundos.

El JSON de Django recorta las horas a milisegundos. Al pasar la base de SQLite a PostgreSQL, eso cambiaría `created_at`
y podría empatar registros que se ordenan por esa hora.
"""

from datetime import datetime, time

from django.core.serializers.json import DjangoJSONEncoder
from django.core.serializers.jsonl import Deserializer  # noqa: F401 - loaddata lo busca en este módulo
from django.core.serializers.jsonl import Serializer as JSONLSerializer


class ExactEncoder(DjangoJSONEncoder):
    def default(self, o):
        if isinstance(o, (datetime, time)):
            return o.isoformat()
        return super().default(o)


class Serializer(JSONLSerializer):
    def _init_options(self):
        super()._init_options()
        self.json_kwargs["cls"] = ExactEncoder
