import os

import cloudinary
import cloudinary.exceptions
import cloudinary.uploader
import cloudinary.utils
from cloudinary_storage.storage import RESOURCE_TYPES, MediaCloudinaryStorage


class FlatCloudinaryStorage(MediaCloudinaryStorage):
    """
    Stockage pour un compte Cloudinary en "dynamic folders".

    Dans ce mode, l'identifiant public d'un fichier est son nom seul : le dossier
    n'est qu'un rangement dans la médiathèque et ne fait plus partie de l'URL.
    Les noms enregistrés en base peuvent encore contenir un dossier
    ("media/logos/fichier_abc"), on ne garde donc que le nom du fichier.
    """

    def _upload(self, name, content):
        options = {
            "use_filename": True,
            "resource_type": self._get_resource_type(name),
            "tags": self.TAG,
        }
        folder = os.path.dirname(name)
        if folder:
            options["asset_folder"] = folder
        return cloudinary.uploader.upload(content, **options)

    def _get_url(self, name):
        public_id = os.path.basename(name)
        resource = cloudinary.CloudinaryResource(
            public_id, default_resource_type=self._get_resource_type(public_id)
        )
        return resource.url

    def delete(self, name):
        public_id = os.path.basename(name)
        response = cloudinary.uploader.destroy(
            public_id,
            invalidate=True,
            resource_type=self._get_resource_type(public_id),
        )
        return response["result"] == "ok"


class FlatRawCloudinaryStorage(FlatCloudinaryStorage):
    """
    Même stockage pour les fichiers bruts (Excel, CSV).

    Les PDF sont rangés comme des images sur le compte Cloudinary : ils restent
    servis par "image/upload" (la diffusion des PDF doit être autorisée dans
    les réglages de sécurité du compte).
    """

    RESOURCE_TYPE = RESOURCE_TYPES["RAW"]

    def _get_resource_type(self, name):
        if name.lower().endswith(".pdf"):
            return RESOURCE_TYPES["IMAGE"]
        return self.RESOURCE_TYPE


class PrivateRawCloudinaryStorage(FlatRawCloudinaryStorage):
    """
    Documents des entreprises : rapports PDF, questionnaires et exports Excel, données importées.

    Quand le réglage PRIVATE_DOCUMENTS est actif, les fichiers sont envoyés sur Cloudinary en
    accès privé ("authenticated") et leur adresse est un lien de téléchargement signé, valable
    quelques minutes. Les pages de l'application ne donnent ce lien qu'après avoir vérifié les
    droits de l'utilisateur. Les fichiers déjà en ligne se basculent avec la commande
    `python manage.py make_documents_private`.
    """

    PRIVATE_TYPE = "authenticated"
    PUBLIC_TYPE = "upload"
    URL_LIFETIME = 300  # secondes

    @property
    def private(self):
        from django.conf import settings

        return getattr(settings, "PRIVATE_DOCUMENTS", False)

    def cloudinary_id(self, name):
        """(public_id, format, resource_type) du fichier enregistré sous `name`."""
        base = os.path.basename(name)
        resource_type = self._get_resource_type(base)
        if resource_type == RESOURCE_TYPES["IMAGE"]:
            # Les PDF sont rangés comme des images : identifiant sans extension.
            public_id, extension = os.path.splitext(base)
            return public_id, extension.lstrip("."), resource_type
        return base, "", resource_type

    def _upload(self, name, content):
        if not self.private:
            return super()._upload(name, content)
        options = {
            "use_filename": True,
            "resource_type": self._get_resource_type(name),
            "tags": self.TAG,
            "type": self.PRIVATE_TYPE,
        }
        folder = os.path.dirname(name)
        if folder:
            options["asset_folder"] = folder
        return cloudinary.uploader.upload(content, **options)

    def _save(self, name, content):
        from django.core.files.uploadedfile import UploadedFile

        name = self._prepend_prefix(self._normalise_name(name))
        response = self._upload(name, UploadedFile(content, name))
        public_id = response["public_id"]
        # Pour un PDF (rangé comme image), Cloudinary renvoie l'identifiant sans extension :
        # on la garde dans le nom enregistré, sinon le fichier serait ensuite cherché en "raw".
        file_format = response.get("format")
        if response.get("resource_type") == RESOURCE_TYPES["IMAGE"] and file_format:
            if not public_id.endswith("." + file_format):
                public_id = f"{public_id}.{file_format}"
        return public_id

    def _get_url(self, name):
        if not self.private:
            return super()._get_url(name)
        import time

        public_id, file_format, resource_type = self.cloudinary_id(name)
        return cloudinary.utils.private_download_url(
            public_id,
            file_format,
            resource_type=resource_type,
            type=self.PRIVATE_TYPE,
            expires_at=int(time.time()) + self.URL_LIFETIME,
        )

    def exists(self, name):
        if not self.private:
            return super().exists(name)
        import cloudinary.api

        public_id, _, resource_type = self.cloudinary_id(name)
        try:
            cloudinary.api.resource(public_id, resource_type=resource_type, type=self.PRIVATE_TYPE)
        except cloudinary.exceptions.NotFound:
            return False
        return True

    def delete(self, name):
        if not self.private:
            return super().delete(name)
        public_id, _, resource_type = self.cloudinary_id(name)
        response = cloudinary.uploader.destroy(
            public_id, invalidate=True, resource_type=resource_type, type=self.PRIVATE_TYPE
        )
        return response["result"] == "ok"

    def change_access(self, name, private=True):
        """Bascule un fichier déjà en ligne entre accès public et privé (identifiant inchangé)."""
        public_id, _, resource_type = self.cloudinary_id(name)
        from_type, to_type = (
            (self.PUBLIC_TYPE, self.PRIVATE_TYPE) if private else (self.PRIVATE_TYPE, self.PUBLIC_TYPE)
        )
        return cloudinary.uploader.rename(
            public_id,
            public_id,
            type=from_type,
            to_type=to_type,
            resource_type=resource_type,
            invalidate=True,
        )
