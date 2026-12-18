"""Types partages pour la publication et la validite des informations officielles."""

from enum import Enum


class PublicationStatut(str, Enum):
    DRAFT = "DRAFT"
    PUBLISHED = "PUBLISHED"
    ARCHIVED = "ARCHIVED"
