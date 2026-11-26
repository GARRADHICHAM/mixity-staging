"""
Bascule les documents déjà en ligne sur Cloudinary en accès privé (ou public avec --revert).

Documents concernés : rapports PDF des évaluations (toutes langues), questionnaires Excel,
exports des questionnaires, données importées (CSV de mesure ethnique).

Ordre de mise en production :
    1. déployer le code (PRIVATE_DOCUMENTS non activé : rien ne change) ;
    2. python manage.py make_documents_private --dry-run   (liste les fichiers)
    3. python manage.py make_documents_private
    4. heroku config:set PRIVATE_DOCUMENTS=1
Retour arrière : heroku config:unset PRIVATE_DOCUMENTS puis make_documents_private --revert.
"""
import cloudinary.exceptions
from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from scoring.models import Evaluation, QuestionSheet, ZoneStatistics


def document_fields():
    """(modèle, champ) de chaque document à protéger, y compris les traductions du PDF."""
    pdf_fields = ["pdf_sheet"] + [
        f"pdf_sheet_{code.replace('-', '_')}" for code, _ in settings.LANGUAGES
    ]
    existing = {field.name for field in Evaluation._meta.get_fields()}
    fields = [(Evaluation, name) for name in pdf_fields if name in existing]
    fields += [(Evaluation, "questions_sheet"), (QuestionSheet, "export"), (ZoneStatistics, "raw_data")]
    return fields


class Command(BaseCommand):
    help = "Passe les documents existants (rapports, exports, données importées) en accès privé sur Cloudinary."

    def add_arguments(self, parser):
        parser.add_argument("--dry-run", action="store_true", help="Liste les fichiers sans rien modifier.")
        parser.add_argument("--revert", action="store_true", help="Repasse les fichiers en accès public.")

    def handle(self, *args, dry_run=False, revert=False, **options):
        files = {}
        for model, field_name in document_fields():
            storage = model._meta.get_field(field_name).storage
            if not hasattr(storage, "change_access"):
                raise CommandError(
                    "Stockage Cloudinary non configuré (CLOUDINARY_URL absente) : commande sans objet ici."
                )
            names = (
                model.objects.exclude(**{f"{field_name}__isnull": True})
                .exclude(**{field_name: ""})
                .values_list(field_name, flat=True)
            )
            for name in names:
                files.setdefault(name, storage)

        target = "public" if revert else "privé"
        self.stdout.write(f"{len(files)} fichier(s) à passer en accès {target}.")
        if dry_run:
            for name in sorted(files):
                self.stdout.write(f"  {name}")
            return

        done, missing, failed = 0, [], []
        for name, storage in sorted(files.items()):
            try:
                storage.change_access(name, private=not revert)
                done += 1
            except cloudinary.exceptions.NotFound:
                # Déjà basculé, ou fichier supprimé de Cloudinary (le PDF sera régénéré au besoin).
                missing.append(name)
            except Exception as error:  # on continue : un fichier en échec n'arrête pas les autres
                failed.append((name, error))

        self.stdout.write(self.style.SUCCESS(f"{done} fichier(s) passé(s) en accès {target}."))
        if missing:
            self.stdout.write(f"{len(missing)} introuvable(s) (déjà basculé(s) ou supprimé(s)) :")
            for name in missing:
                self.stdout.write(f"  {name}")
        if failed:
            self.stdout.write(self.style.ERROR(f"{len(failed)} en erreur :"))
            for name, error in failed:
                self.stdout.write(f"  {name} : {error}")
            raise CommandError("Certains fichiers n'ont pas été basculés : relancer la commande.")
