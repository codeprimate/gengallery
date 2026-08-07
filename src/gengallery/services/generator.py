#!/usr/bin/env python

import hashlib
import json
import os
import shutil
import subprocess
import time
from datetime import datetime
from pathlib import Path

import markdown
import yaml
from jinja2 import Environment, FileSystemLoader
from rich.console import Console

from gengallery.constants import FACE_DEFAULT_AUTO_TAG_PREFIX, PUBLIC_HTML_SEGMENT
from gengallery.services.face_labeling import load_identities
from gengallery.services.people_galleries import (
    PeopleContext,
    build_people_context,
    cleanup_people_artifacts,
    cleanup_stale_people_pages,
    collect_stale_page_hashes,
    derive_people_index_storage_token_hash_hex,
    export_avatar,
    parse_people_galleries_config,
    people_index_page_hash,
    read_prior_manifest,
    resolve_cover_crop_path,
    resolve_published_identities,
    resolve_unnamed_cover_crop_path,
    write_people_galleries_manifest,
)
from gengallery.services.pipeline_types import OutputPath, SiteBuildResult
from gengallery.services.site_htpasswd import (
    SITE_HTPASSWD_FILENAME,
    SiteHtpasswdError,
    write_site_htpasswd_from_config,
)
from gengallery.services.template_helpers import (
    build_template_globals,
    is_person_auto_tag,
    load_identity_display_names,
)
from gengallery.services.urls import base_path_from_config, normalize_base_path

console = Console()
PROTECTED_PAGE_HASH_LENGTH = 16
PROTECTED_PAGE_EXTENSION = '.html'
LEGACY_PROTECTED_PAGE_FILENAME = 'gallery.html'
LISTING_FEATURED_TAG = 'featured'


def _gallery_media_sort_key(item: dict) -> tuple:
    exif = item.get('exif') or {}
    dt = exif.get('DateTimeOriginal') or ''
    return (dt, item.get('id', ''))


def build_gallery_media_timeline(gallery: dict) -> list:
    """Images and videos in one list, reverse chronological by EXIF date (gallery_processor sort)."""
    merged = list(gallery.get('images') or []) + list(gallery.get('videos') or [])
    merged.sort(key=_gallery_media_sort_key, reverse=True)
    return merged


def neighbors_in_timeline(timeline: list, item_id: str) -> tuple:
    """Return (previous_item, next_item) for prev/next arrows across images and videos."""
    for i, item in enumerate(timeline):
        if item.get('id') == item_id:
            prev_item = timeline[i - 1] if i > 0 else None
            next_item = timeline[i + 1] if i < len(timeline) - 1 else None
            return prev_item, next_item
    return None, None

def load_config():
    """Load and parse the YAML configuration file."""
    with open('config.yaml') as f:
        data = yaml.safe_load(f)
    data["base_path"] = normalize_base_path(data.get("base_path"))
    return data

def load_galleries_data(output_path):
    """Load the galleries metadata from JSON."""
    galleries_json_path = os.path.join(output_path, 'metadata', 'galleries.json')
    with open(galleries_json_path) as f:
        return json.load(f)

def markdown_filter(text):
    """Convert markdown text to HTML."""
    return markdown.markdown(text)

def generate_tailwind_css(quiet=False):
    """Generate minified Tailwind CSS from input file using npx."""
    subprocess.run([
        "npx", "tailwindcss",
        "-i", "templates/tailwind/tailwind_input.css",
        "-o", "templates/tailwind/tailwind.css",
        "--config", "templates/tailwind/tailwind.config.js",
        "--minify"
    ], check=True, capture_output=quiet)

def generate_tag_hash(tag):
    """Generate a short hash for a tag name."""
    return hashlib.sha256(tag.encode()).hexdigest()[:12]


def create_jinja_environment(
    config: dict | None = None,
    people_context: PeopleContext | None = None,
) -> Environment:
    """Create a Jinja environment with shared template globals."""
    env = Environment(loader=FileSystemLoader('templates'))
    env.filters['markdown'] = markdown_filter
    face_cfg = (config or {}).get("faces", {})
    auto_tag_prefix = face_cfg.get("auto_tag_prefix", FACE_DEFAULT_AUTO_TAG_PREFIX)
    display_names = load_identity_display_names()
    env.globals.update(
        build_template_globals(display_names, auto_tag_prefix, people_context)
    )
    env.globals["generate_tag_hash"] = generate_tag_hash
    env.globals["base_path"] = base_path_from_config(config)
    return env

def generate_gallery_listing_pages(
    config, galleries_data, output_path, env, people_cfg=None
) -> dict[str, int]:
    """
    Generate HTML pages for gallery listings, grouped by tags.

    Returns:
        dict mapping tag name to gallery count.
    """
    template = env.get_template('index.html.jinja')
    all_tags = set()
    tag_galleries = {}

    for gallery in galleries_data['galleries']:
        if gallery.get('unlisted', False):
            continue
        is_encrypted = gallery.get('encrypted', False)
        if is_encrypted:
            tags = gallery.get('tags', [])
            if LISTING_FEATURED_TAG not in tags:
                continue
            featured_list = tag_galleries.setdefault(LISTING_FEATURED_TAG, [])
            if any(g.get('id') == gallery.get('id') for g in featured_list):
                continue
            featured_list.append(gallery)
            continue
        for tag in gallery['tags']:
            all_tags.add(tag)
            if tag not in tag_galleries:
                tag_galleries[tag] = []
            tag_galleries[tag].append(gallery)

    if people_cfg is None:
        people_cfg = parse_people_galleries_config(config)
    auto_tag_prefix = people_cfg.auto_tag_prefix

    for tag, galleries in tag_galleries.items():
        if people_cfg.enabled and is_person_auto_tag(tag, auto_tag_prefix):
            continue

        context = {
            'site_name': config['site_name'],
            'author': config['author'],
            'galleries': galleries,
            'current_year': datetime.now().year,
            'last_updated': galleries_data['last_updated'],
            'tag': tag,
            'all_tags': sorted(list(all_tags)),
            'page_title': tag
        }

        rendered_html = template.render(context)
        
        tag_hash = generate_tag_hash(tag)
        output_file = os.path.join(output_path, 'public_html', f'{tag_hash}.html')
        
        os.makedirs(os.path.dirname(output_file), exist_ok=True)
        with open(output_file, 'w') as f:
            f.write(rendered_html)

        if tag == LISTING_FEATURED_TAG:
            index_file = os.path.join(output_path, 'public_html', 'index.html')
            shutil.copy2(output_file, index_file)

    return {tag: len(gals) for tag, gals in tag_galleries.items()}


def _people_site_base_context(config: dict, galleries_data: dict) -> dict:
    return {
        'site_name': config['site_name'],
        'author': config['author'],
        'current_year': datetime.now().year,
        'last_updated': galleries_data.get('last_updated', ''),
    }


def generate_people_site(
    config: dict,
    galleries_data: dict,
    store,
    output_path: str,
    env: Environment,
    published,
    omitted,
    people_cfg,
    source_path: str,
) -> None:
    """Generate person gallery pages, people index, avatars, and cleanup stale pages."""
    if not people_cfg.enabled:
        cleanup_people_artifacts(output_path, people_cfg, store)
        return

    prior = read_prior_manifest(output_path)
    base_context = _people_site_base_context(config, galleries_data)
    public_html = os.path.join(output_path, PUBLIC_HTML_SEGMENT)

    for identity in published:
        entry = store.identities.get(identity.slug)
        avatar_url = None
        crop = None
        if entry:
            crop = resolve_cover_crop_path(entry, source_path)
        elif identity.is_unidentified:
            crop = resolve_unnamed_cover_crop_path(
                identity.slug, galleries_data, source_path, people_cfg
            )
        if crop is not None:
            rel = export_avatar(identity.slug, crop, output_path)
            avatar_url = f"/{rel}" if rel else None

        person_context = {
            **base_context,
            'identity': identity,
            'display_name': identity.display_name,
            'bio': identity.bio,
            'stats': identity.stats,
            'photo_groups': identity.photo_groups,
            'avatar_url': avatar_url,
            'page_title': identity.display_name,
        }
        template = env.get_template('person.html.jinja')
        rendered = template.render(person_context)
        page_path = os.path.join(public_html, f'{identity.page_hash}.html')
        os.makedirs(os.path.dirname(page_path), exist_ok=True)
        with open(page_path, 'w') as fh:
            fh.write(rendered)

    if published:
        index_hash = people_index_page_hash()
        named_identities = sorted(
            (p for p in published if not p.is_unidentified),
            key=lambda p: p.display_name.lower(),
        )
        unidentified_identities = sorted(
            (p for p in published if p.is_unidentified),
            key=lambda p: p.display_name.lower(),
        )
        index_context = {
            **base_context,
            'identities': named_identities,
            'unidentified_identities': unidentified_identities,
            'page_title': people_cfg.nav_label,
        }
        index_template = env.get_template('people_index.html.jinja')
        index_html = index_template.render(index_context)
        index_path = os.path.join(public_html, f'{index_hash}.html')
        with open(index_path, 'w') as fh:
            fh.write(index_html)

        if people_cfg.password:
            token_hash = derive_people_index_storage_token_hash_hex(people_cfg.password)
            login_context = {
                **base_context,
                'page_title': people_cfg.nav_label,
                'storage_token_hash_hex': token_hash,
                'protected_index_page': f'../{index_hash}.html',
            }
            login_template = env.get_template('people_login.html.jinja')
            login_html = login_template.render(login_context)
            login_dir = os.path.join(public_html, 'people')
            os.makedirs(login_dir, exist_ok=True)
            login_path = os.path.join(login_dir, 'index.html')
            with open(login_path, 'w') as fh:
                fh.write(login_html)

    write_people_galleries_manifest(output_path, people_cfg, published, omitted)
    stale = collect_stale_page_hashes(prior, published, people_cfg, store)
    cleanup_stale_people_pages(output_path, stale)


def get_gallery_templates(env):
    """Get all templates needed for gallery generation."""
    return {
        'login': env.get_template('gallery_login.html.jinja'),
        'gallery': env.get_template('gallery.html.jinja'),
        'encrypted_gallery': env.get_template('encrypted_gallery.html.jinja'),
        'image': env.get_template('image.html.jinja'),
        'encrypted_image': env.get_template('encrypted_image.html.jinja'),
        'video': env.get_template('video.html.jinja'),
        'encrypted_video': env.get_template('encrypted_video.html.jinja'),
    }

def get_gallery_config(gallery):
    """Determine gallery configuration and templates to use."""
    is_encrypted = gallery.get('encrypted', False)
    requires_login = bool(gallery.get('requires_login', False))
    
    if is_encrypted:
        return {
            'output_filename': get_protected_gallery_filename(gallery),
            'needs_login': True,
            'gallery_template': 'encrypted_gallery',
            'image_template': 'encrypted_image',
            'video_template': 'encrypted_video',
        }
    elif requires_login:
        return {
            'output_filename': get_protected_gallery_filename(gallery),
            'needs_login': True,
            'gallery_template': 'gallery',
            'image_template': 'image',
            'video_template': 'video',
        }
    else:
        return {
            'output_filename': 'index.html',
            'needs_login': False,
            'gallery_template': 'gallery',
            'image_template': 'image',
            'video_template': 'video',
        }

def get_protected_gallery_filename(gallery):
    """Build deterministic obfuscated page filename for protected galleries."""
    verifier_hash = gallery.get('storage_token_hash_hex')
    if not verifier_hash or len(verifier_hash) < PROTECTED_PAGE_HASH_LENGTH:
        raise ValueError(
            f"Protected gallery '{gallery.get('id', 'unknown')}' is missing a valid storage_token_hash_hex"
        )

    protected_page_id = verifier_hash[:PROTECTED_PAGE_HASH_LENGTH]
    return f'{protected_page_id}{PROTECTED_PAGE_EXTENSION}'

def generate_login_page(templates, context, gallery_dir):
    """Generate login page for protected galleries."""
    login_html = templates['login'].render(context)
    login_path = os.path.join(gallery_dir, 'index.html')
    os.makedirs(os.path.dirname(login_path), exist_ok=True)
    with open(login_path, 'w') as f:
        f.write(login_html)

def generate_gallery_index(templates, template_key, context, gallery_dir, output_filename):
    """Generate main gallery index page."""
    gallery_html = templates[template_key].render(context)
    output_path = os.path.join(gallery_dir, output_filename)
    os.makedirs(os.path.dirname(output_path), exist_ok=True)
    with open(output_path, 'w') as f:
        f.write(gallery_html)

def remove_legacy_protected_gallery_page(gallery_dir, output_filename):
    """Remove stale legacy protected page so direct legacy URL cannot be used."""
    if output_filename == LEGACY_PROTECTED_PAGE_FILENAME:
        return

    legacy_page_path = os.path.join(gallery_dir, LEGACY_PROTECTED_PAGE_FILENAME)
    if os.path.exists(legacy_page_path):
        os.remove(legacy_page_path)

def generate_image_pages(templates, template_key, gallery, output_path, context):
    """Generate individual image pages for a gallery."""
    timeline = build_gallery_media_timeline(gallery)
    for image in gallery['images']:
        nav_prev, nav_next = neighbors_in_timeline(timeline, image['id'])

        image_context = {
            **context,
            'image': image,
            'nav_prev': nav_prev,
            'nav_next': nav_next,
        }

        rendered_html = templates[template_key].render(image_context)
        output_file = os.path.join(
            output_path,
            'public_html',
            f"galleries/{gallery['id']}/{image['id']}.html"
        )
        
        os.makedirs(os.path.dirname(output_file), exist_ok=True)
        with open(output_file, 'w') as f:
            f.write(rendered_html)


def generate_video_pages(templates, template_key, gallery, output_path, context):
    """Generate individual video detail pages for a gallery."""
    videos = gallery.get('videos') or []
    timeline = build_gallery_media_timeline(gallery)
    for video in videos:
        nav_prev, nav_next = neighbors_in_timeline(timeline, video['id'])
        video_context = {
            **context,
            'video': video,
            'nav_prev': nav_prev,
            'nav_next': nav_next,
        }
        rendered_html = templates[template_key].render(video_context)
        output_file = os.path.join(
            output_path,
            'public_html',
            f"galleries/{gallery['id']}/{video['id']}.html",
        )
        os.makedirs(os.path.dirname(output_file), exist_ok=True)
        with open(output_file, 'w') as f:
            f.write(rendered_html)


def generate_gallery_pages(
    config,
    galleries_data,
    output_path,
    people_context: PeopleContext | None = None,
) -> list[dict]:
    """
    Generate individual gallery and image pages.

    Returns:
        list of gallery summary dicts for each processed gallery.
    """
    env = create_jinja_environment(config, people_context)

    templates = get_gallery_templates(env)
    gallery_summaries = []

    for gallery in galleries_data['galleries']:
        num_videos = len(gallery.get('videos') or [])
        gallery_config = get_gallery_config(gallery)
        context = {
            'site_name': config['site_name'],
            'author': config['author'],
            'gallery': gallery,
            'current_year': datetime.now().year,
            'protected_gallery_page': gallery_config['output_filename'],
            'media_timeline': build_gallery_media_timeline(gallery),
        }

        gallery_dir = os.path.join(output_path, 'public_html', 'galleries', gallery['id'])
        os.makedirs(gallery_dir, exist_ok=True)

        if gallery_config['needs_login']:
            generate_login_page(templates, context, gallery_dir)

        generate_gallery_index(
            templates,
            gallery_config['gallery_template'],
            context,
            gallery_dir,
            gallery_config['output_filename']
        )
        if gallery_config['needs_login']:
            remove_legacy_protected_gallery_page(gallery_dir, gallery_config['output_filename'])

        generate_image_pages(
            templates,
            gallery_config['image_template'],
            gallery,
            output_path,
            context
        )

        if num_videos > 0:
            generate_video_pages(
                templates,
                gallery_config['video_template'],
                gallery,
                output_path,
                context,
            )

        valid_html = {'index.html', gallery_config['output_filename']}
        valid_html |= {f"{img['id']}.html" for img in gallery['images']}
        valid_html |= {f"{video['id']}.html" for video in gallery.get('videos') or []}
        for fname in os.listdir(gallery_dir):
            if fname.endswith('.html') and fname not in valid_html:
                os.remove(os.path.join(gallery_dir, fname))

        gallery_summaries.append({
            'title': gallery.get('title', gallery['id']),
            'image_count': len(gallery['images']),
            'video_count': num_videos,
            'is_featured': LISTING_FEATURED_TAG in gallery.get('tags', []),
            'is_encrypted': gallery.get('encrypted', False),
            'is_unlisted': gallery.get('unlisted', False),
        })

    return gallery_summaries

def generate_404_page(config, output_path, people_context: PeopleContext | None = None):
    """Generate the 404 error page."""
    env = create_jinja_environment(config, people_context)
    template = env.get_template('404.html.jinja')

    context = {
        'site_name': config['site_name'],
        'author': config['author'],
        'current_year': datetime.now().year
    }

    rendered_html = template.render(context)

    output_file = os.path.join(output_path, 'public_html', '404.html')
    with open(output_file, 'w') as f:
        f.write(rendered_html)

def copy_static_files(config, output_path) -> list[str]:
    """
    Copy static assets to the public directory.

    Returns:
        list of asset basenames successfully copied.
    """
    os.makedirs(os.path.join(output_path, 'public_html', 'css'), exist_ok=True)
    os.makedirs(os.path.join(output_path, 'public_html', 'js'), exist_ok=True)
    os.makedirs(os.path.join(output_path, 'public_html', 'images'), exist_ok=True)

    files_to_copy = [
        ('templates/site.css', 'public_html/css/site.css'),
        ('templates/site.js', 'public_html/js/site.js'),
        ('templates/tailwind/tailwind.css', 'public_html/css/tailwind.css'),
        ('templates/favicon.ico', 'public_html/favicon.ico'),
        ('templates/robots.txt', 'public_html/robots.txt'),
        ('templates/images/encrypted-listing-cover.svg', 'public_html/images/encrypted-listing-cover.svg'),
    ]

    copied = []
    for src_rel, dest_rel in files_to_copy:
        dest = os.path.join(output_path, dest_rel)
        if os.path.exists(src_rel):
            shutil.copy2(src_rel, dest)
            copied.append(os.path.basename(src_rel))
    return copied

def get_directory_size(path) -> tuple[int, int]:
    """Calculate the total size of a directory in bytes."""
    total_size = 0
    file_count = 0
    for dirpath, _, filenames in os.walk(path):
        for filename in filenames:
            file_path = os.path.join(dirpath, filename)
            if not os.path.islink(file_path):
                total_size += os.path.getsize(file_path)
                file_count += 1
    return total_size, file_count


def run() -> SiteBuildResult:
    """
    Generate the full static site.

    Produces no console output.

    Returns:
        SiteBuildResult with all data needed for the orchestrator to render output.
    """
    t0 = time.time()
    errors: list[dict] = []

    cfg = load_config()
    galleries_data = load_galleries_data(cfg['output_path'])
    store = load_identities(Path.cwd())
    people_cfg = parse_people_galleries_config(cfg)
    source_path = cfg.get('source_path', './galleries')

    if people_cfg.enabled:
        published, omitted = resolve_published_identities(
            people_cfg, galleries_data, store, source_path
        )
    else:
        published, omitted = [], []

    people_context = build_people_context(people_cfg, published)
    env = create_jinja_environment(cfg, people_context)

    tags = generate_gallery_listing_pages(
        cfg, galleries_data, cfg['output_path'], env, people_cfg
    )
    generate_people_site(
        cfg,
        galleries_data,
        store,
        cfg['output_path'],
        env,
        published,
        omitted,
        people_cfg,
        source_path,
    )
    gallery_summaries = generate_gallery_pages(
        cfg, galleries_data, cfg['output_path'], people_context
    )

    generate_404_page(cfg, cfg['output_path'], people_context)
    assets_copied: list[str] = []

    try:
        generate_tailwind_css(quiet=True)
        assets_copied.append('tailwind.css')
    except Exception as e:
        errors.append({'stage': 'Tailwind CSS', 'type': type(e).__name__, 'error': str(e)})

    assets_copied.extend(copy_static_files(cfg, cfg['output_path']))

    try:
        htpasswd_status = write_site_htpasswd_from_config(cfg, cfg['output_path'])
        if htpasswd_status == "written":
            assets_copied.append(SITE_HTPASSWD_FILENAME)
    except SiteHtpasswdError as e:
        errors.append({'stage': 'Site .htpasswd', 'type': 'SiteHtpasswdError', 'error': str(e)})

    public_html_path = os.path.join(cfg['output_path'], 'public_html')
    output_paths: list[OutputPath] = []
    path_specs = [
        ("Public HTML", public_html_path),
        ("Galleries", os.path.join(public_html_path, 'galleries')),
        ("CSS", os.path.join(public_html_path, 'css')),
        ("JavaScript", os.path.join(public_html_path, 'js')),
    ]
    for label, path in path_specs:
        if os.path.exists(path):
            size_bytes, file_count = get_directory_size(path)
        else:
            size_bytes, file_count = 0, 0
        output_paths.append(OutputPath(
            label=label,
            path=path,
            file_count=file_count,
            size_bytes=size_bytes,
        ))

    return SiteBuildResult(
        galleries=gallery_summaries,
        tags=tags,
        assets_copied=assets_copied,
        output_paths=output_paths,
        errors=errors,
        elapsed=time.time() - t0,
    )


def main():
    """Entry point for standalone invocation."""
    result = run()

    for gallery in result.galleries:
        flags = []
        if gallery['is_featured']:
            flags.append('⭐')
        if gallery['is_encrypted']:
            flags.append('🔒')
        flag_str = ' '.join(flags)
        img_str = f"{gallery['image_count']} img" if gallery['image_count'] else ''
        vid_str = f"{gallery['video_count']} vid" if gallery['video_count'] else ''
        media = '  ·  '.join(x for x in (img_str, vid_str) if x)
        console.print(f"  [blue]{gallery['title']}[/] {flag_str}  {media}")

    for tag, count in result.tags.items():
        console.print(f"  Tag: {tag} ({count})")

    console.print(f"  Assets: {', '.join(result.assets_copied)}")

    for err in result.errors:
        console.print(f"  [red]✗[/] {err['stage']}: {err['error']}")

    elapsed_str = f"[dim]{result.elapsed:.2f}s[/]"
    if result.errors:
        console.print(f"  [red]Site generation completed with errors[/]  ·  {elapsed_str}")
    else:
        console.print(f"  [green]✨ Site generated successfully[/]  ·  {elapsed_str}")


if __name__ == "__main__":
    main()
