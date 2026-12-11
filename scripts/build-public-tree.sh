#!/usr/bin/env bash
# Публичное дерево GitHub Pages. seo-agent, scripts, scheduled сюда не входят.
set -euo pipefail
cd "$(dirname "$0")/.."
rm -rf _site
mkdir -p _site

rsync -a \
  --exclude '.git/' \
  --exclude '.github/' \
  --exclude '.cursor/' \
  --exclude 'seo-agent/' \
  --exclude 'scripts/' \
  --exclude 'scheduled/' \
  --exclude 'worker/' \
  --exclude 'docs/' \
  --exclude 'Обновление/' \
  --exclude 'node_modules/' \
  --exclude '.env' \
  --exclude '.env.*' \
  --exclude '_site/' \
  --exclude '_live-check/' \
  --exclude '_design-concepts/' \
  --exclude 'dev-preview/' \
  --exclude '_config.yml' \
  --exclude '.gitignore' \
  --exclude '*.md' \
  --exclude '*.py' \
  --exclude '*.pyc' \
  --exclude '*.toml' \
  --exclude 'Gemfile*' \
  --exclude 'package*.json' \
  --exclude 'wrangler.toml' \
  ./ _site/

rm -rf _site/seo-agent _site/scripts _site/scheduled _site/worker _site/docs _site/Обновление \
       _site/.github _site/.cursor _site/node_modules _site/_live-check _site/dev-preview
find _site -type f \( -name '*.md' -o -name '*.py' -o -name '*.toml' -o -name '.env*' \) -delete

test ! -e _site/seo-agent
test ! -e _site/scripts
test ! -e _site/scheduled
test ! -e _site/worker
test -f _site/index.html
test -f _site/robots.txt
echo "Public file count: $(find _site -type f | wc -l)"
