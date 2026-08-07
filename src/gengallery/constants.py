"""Shared literals for CLI, services, and validation (single source of truth)."""

# CLI identity (console script name and help banner)
CLI_APP_NAME = "gengallery"

# Command names (CLI subcommands)
CMD_INIT = "init"
CMD_UPDATE = "update"
CMD_PUSH = "push"
CMD_SERVE = "serve"
CMD_PUSH_SSH = "ssh"
CMD_FACES = "faces"

# Faces subcommands
CMD_FACES_ASSIGN = "assign"
CMD_FACES_UNASSIGN = "unassign"
CMD_FACES_REJECT = "reject"
CMD_FACES_SHOW = "show"
CMD_FACES_MERGE = "merge"
CMD_FACES_RECLUSTER = "recluster"
CMD_FACES_PROPAGATE = "propagate"
CMD_FACES_LIST_UNNAMED = "list-unnamed"

CMD_PEOPLE = "people"
CMD_PEOPLE_LIST = "list"
CMD_PEOPLE_PREVIEW = "preview"

CMD_DESCRIBE = "describe"

# Push provider identifiers (extensible; only ssh is registered in this release)
PUSH_PROVIDER_SSH = "ssh"

# Project layout
CONFIG_FILENAME = "config.yaml"
PACKAGE_JSON_FILENAME = "package.json"
GALLERIES_DIRNAME = "galleries"
TEMPLATES_DIRNAME = "templates"
PUBLIC_HTML_SEGMENT = "public_html"

# Packaged init scaffold (`gengallery.assets.scaffold`)
SCAFFOLD_EXAMPLE_GALLERY_DIRNAME = "example"

# SSH deploy defaults (parity with historical deploy_ssh when keys omitted from config)
SSH_DEFAULT_USER = "admin"
SSH_DEFAULT_HOST = "gallery.nil42.com"
SSH_DEFAULT_DESTINATION = "/data/gallery/"
SSH_DEFAULT_GROUP = "www-data"

# Serve defaults
DEFAULT_SERVE_PORT = 8000
SERVE_BIND_HOST = "127.0.0.1"
SERVE_PORT_MIN = 1
SERVE_PORT_MAX = 65535

# Process exit codes
EXIT_SUCCESS = 0
EXIT_USER_ERROR = 1

# Face pipeline: shared model cache (XDG Base Directory; not per-project)
ENV_XDG_CACHE_HOME = "XDG_CACHE_HOME"
XDG_CACHE_APP_DIRNAME = "gengallery"
FACE_MODELS_SUBDIR = "models"
FACE_MODEL_BUNDLE = "buffalo_l"
FACE_MODEL_BUNDLE_VERSION = "insightface-buffalo-l-v1"

IDENTITIES_YAML = "galleries/identities.yaml"

# Face pipeline cache under {source_path}/_metadata/ (not export)
GALLERIES_METADATA_DIR = "_metadata"
FACES_INDEX_JSON = "index.json"
FACES_CLUSTERS_DIR = "clusters"
FACES_CLUSTERS_LATEST_JSON = "clusters/latest.json"
FACES_DETECTIONS_DIR = "detections"
FACES_EMBEDDINGS_DIR = "embeddings"
FACES_CROPS_DIR = "crops"

# Export metadata: per-image face assignment field (Option B)
EXPORT_IMAGE_FACES_FIELD = "faces"
EXPORT_GALLERY_IDENTITIES_FIELD = "identities"

FACE_SCHEMA_VERSION = 1

# Face config defaults
FACE_DEFAULT_MATCH_THRESHOLD = 0.55
FACE_DEFAULT_CLUSTER_THRESHOLD = 0.45
FACE_DEFAULT_MIN_FACE_SIZE_PX = 40
FACE_DEFAULT_MIN_DETECTION_CONFIDENCE = 0.50
FACE_DEFAULT_AUTO_TAG_PREFIX = "person:"
FACE_ANONYMOUS_IDENTITY_PREFIX = "id_unnamed_"
FACE_UNASSIGNED_LIST_LABEL = "unassigned"
FACE_DEFAULT_HDBSCAN_MIN_CLUSTER_SIZE = 2

# Face identity slug pattern
FACE_SLUG_PATTERN = r"^[a-z][a-z0-9-]*$"

# Pipeline progress display
PROGRESS_ELLIPSIS = "…"
PROGRESS_FILENAME_MAX_LENGTH = 40
PROGRESS_STAGE_IMAGE_PROCESSING = "Image Processing"
PROGRESS_STAGE_FACE_DETECTION = "Face Detection"
PROGRESS_STAGE_VIDEO_PROCESSING = "Video Processing"
PROGRESS_STAGE_FACE_MATCHING = "Matching identities"
PROGRESS_STAGE_FACE_CLUSTERING = "Clustering faces"
PROGRESS_STAGE_FACE_FINALIZING = "Finalizing face index"

# Face provenance values
FACE_PROVENANCE_POSITIVE = "positive"
FACE_PROVENANCE_NEGATIVE_BLOCKED = "negative_blocked"
FACE_PROVENANCE_PROPAGATED = "propagated"
FACE_PROVENANCE_CLUSTER = "cluster"
FACE_PROVENANCE_UNASSIGNED = "unassigned"

# People galleries feature
PEOPLE_INDEX_HASH_TAG = "people:index"
PEOPLE_INDEX_LOGIN_ID = "people:index"
PEOPLE_AVATARS_PUBLIC_DIR = "people/avatars"
PEOPLE_LOGIN_PUBLIC_DIR = "people"
PEOPLE_BIO_MAX_LENGTH = 2000
PEOPLE_GALLERIES_DEFAULT_NAV_LABEL = "People"
PEOPLE_GALLERIES_MANIFEST_REL_PATH = "metadata/people_galleries.json"
PEOPLE_AVATAR_MAX_DIMENSION_PX = 256
PEOPLE_TAG_HASH_LENGTH = 12

CONFIG_PEOPLE_GALLERIES_SECTION = "people_galleries"
CONFIG_PEOPLE_GALLERIES_ENABLED = "enabled"
CONFIG_PEOPLE_GALLERIES_PASSWORD = "password"
CONFIG_PEOPLE_GALLERIES_WHITELIST = "whitelist"
CONFIG_PEOPLE_GALLERIES_BLACKLIST = "blacklist"
CONFIG_PEOPLE_GALLERIES_NAV_LABEL = "nav_label"
CONFIG_PEOPLE_GALLERIES_INCLUDE_UNIDENTIFIED = "include_unidentified"

PEOPLE_UNIDENTIFIED_DISPLAY_PREFIX = "Unidentified"

OMIT_FEATURE_DISABLED = "feature_disabled"
OMIT_UNNAMED = "unnamed"
OMIT_BLACKLISTED = "blacklisted"
OMIT_NOT_WHITELISTED = "not_whitelisted"
OMIT_NO_PUBLIC_PHOTOS = "no_public_photos"

# Auto-describe (CLI: gengallery describe)
CONFIG_AUTO_DESCRIBE_SECTION = "auto_describe"
CONFIG_AUTO_DESCRIBE_PROVIDER = "provider"
CONFIG_AUTO_DESCRIBE_MODEL = "model"
CONFIG_AUTO_DESCRIBE_OLLAMA = "ollama"
CONFIG_AUTO_DESCRIBE_OLLAMA_BASE_URL = "base_url"

AUTO_DESCRIBE_PROVIDER_OLLAMA = "ollama"
AUTO_DESCRIBE_PROVIDER_OPENROUTER = "openrouter"

AUTO_DESCRIBE_DEFAULT_OLLAMA_MODEL = "gemma4:12b-mlx"
AUTO_DESCRIBE_DEFAULT_OPENROUTER_MODEL = "google/gemma-4-26b-a4b-it"
AUTO_DESCRIBE_DEFAULT_OLLAMA_BASE_URL = "http://localhost:11434"

ENV_OPENROUTER_API_KEY = "OPENROUTER_API_KEY"
AUTO_DESCRIBE_OPENROUTER_BASE_URL = "https://openrouter.ai/api/v1"

AUTO_DESCRIBE_HTTP_TIMEOUT_SECONDS = 120.0
AUTO_DESCRIBE_MAX_EDGE_PX = 1024
AUTO_DESCRIBE_JPEG_QUALITY = 85

AUTO_DESCRIBE_ASSETS_SUBDIR = "auto_describe"
AUTO_DESCRIBE_PROMPT_FILENAME = "prompt.yaml"
AUTO_DESCRIBE_EXTRA_GUIDANCE_HEADING = "Additional guidance"

PROGRESS_STAGE_AUTO_DESCRIBE = "Auto Describe"
