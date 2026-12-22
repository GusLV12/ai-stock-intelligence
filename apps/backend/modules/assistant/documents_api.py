from rest_framework import serializers
from rest_framework.exceptions import NotFound
from rest_framework.response import Response
from rest_framework.views import APIView

from .documents import MAX_BYTES, DocumentError, add_document
from .models import Document


def _row(doc) -> dict:
    fields = ("id", "name", "pages", "pages_without_text", "created_at")
    return {k: getattr(doc, k) for k in fields}


class DocumentsView(APIView):
    def get(self, request):
        return Response([_row(d) for d in Document.objects.filter(owner=request.user)])

    def post(self, request):
        upload = request.FILES.get("file")
        if upload is None:
            raise serializers.ValidationError({"file": "Elige un archivo PDF o TXT."})
        if upload.size > MAX_BYTES:
            raise serializers.ValidationError({"file": "El archivo supera 10 MB."})
        try:
            doc = add_document(request.user, upload.name, upload.read())
        except DocumentError as exc:
            raise serializers.ValidationError({"file": str(exc)}) from None
        return Response(_row(doc), status=201)


class DocumentDetailView(APIView):
    def delete(self, request, pk):
        deleted, _ = Document.objects.filter(owner=request.user, pk=pk).delete()
        if not deleted:
            raise NotFound("Documento no encontrado.")
        return Response(status=204)
