#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
Скрипт для реорганизации папок со страницами в иерархическую структуру
на основе URL зависимостей из documentation.json
"""

import os
import re
import shutil
import json
import sys
import io
from pathlib import Path
from urllib.parse import urlparse

# Настройка UTF-8 для вывода в консоль (для Windows)
if sys.platform == 'win32':
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')
    sys.stderr = io.TextIOWrapper(sys.stderr.buffer, encoding='utf-8', errors='replace')

def load_documentation_json(json_file='documentation.json'):
    """Загружает documentation.json и возвращает список записей"""
    try:
        with open(json_file, 'r', encoding='utf-8') as f:
            data = json.load(f)
        
        print(f"✓ Загружено {len(data)} записей из {json_file}")
        return data
        
    except Exception as e:
        print(f"❌ Ошибка при загрузке {json_file}: {e}")
        return []

def normalize_title(title):
    """Нормализует title для сопоставления с именем папки"""
    # Убираем " | " разделитель (title в JSON: "Название | 1С:Предприятие.Элемент")
    # В папке: "page_XXX_Название _ 1С_Предприятие.Элемент"
    if ' | ' in title:
        title = title.replace(' | ', ' _ ')
    
    # :: заменяется на __ (двойное подчеркивание)
    # : заменяется на _ (одинарное подчеркивание)
    normalized = title.replace('::', '__').replace(':', '_')
    normalized = normalized.replace('/', '_').replace('\\', '_')
    return normalized

def get_url_depth_and_parent(url, base_path='/console/help/element/8.1/docs/stdlib/element/'):
    """
    Определяет глубину URL и возможного родителя
    
    Например:
    .../element/ -> depth=0, parent=None
    .../element/Std/ -> depth=1, parent=.../element/
    .../element/Std/V8/ -> depth=2, parent=.../element/Std/
    .../element/Std/V8/Администрирование/ -> depth=3, parent=.../element/Std/V8/
    """
    if not url:
        return 0, None
    
    parsed = urlparse(url)
    path = parsed.path
    
    # Убираем базовый путь
    if base_path in path:
        relative_path = path.split(base_path)[1]
    else:
        # Если base_path не найден, возвращаем depth=0
        return 0, None
    
    # Убираем trailing slash и разбиваем на части
    parts = [p for p in relative_path.strip('/').split('/') if p]
    depth = len(parts)
    
    # Определяем родительский URL
    if depth > 1:
        parent_parts = parts[:-1]
        parent_path = base_path + '/'.join(parent_parts) + '/'
        # Восстанавливаем полный URL
        parent_url = f"{parsed.scheme}://{parsed.netloc}{parent_path}"
        return depth, parent_url
    
    return depth, None

def build_hierarchy_map(pages_dir, json_file='documentation.json'):
    """
    Строит карту иерархии: URL -> папка
    Использует documentation.json для получения URL
    """
    pages_path = Path(pages_dir)
    url_to_folder = {}
    folder_to_url = {}
    
    print("\n🔍 Загружаю documentation.json...")
    doc_entries = load_documentation_json(json_file)
    
    # Строим карту: нормализованный title -> URL
    title_to_url = {}
    for entry in doc_entries:
        url = entry.get('url')
        title = entry.get('title', '')
        if url and title:
            normalized_title = normalize_title(title)
            title_to_url[normalized_title] = url
    
    print(f"  ✓ Построена карта: {len(title_to_url)} title -> URL")
    
    print("\n🔍 Сопоставляю папки с URL...")
    
    # Собираем информацию о всех папках
    all_folders = list(pages_path.rglob('page.html'))
    print(f"  Найдено {len(all_folders)} папок с page.html")
    
    matched = 0
    unmatched = 0
    
    for html_file in sorted(all_folders):
        folder = html_file.parent
        folder_name = folder.name
        
        # Извлекаем title из имени папки (формат: page_XXX_Title)
        match = re.match(r'page_\d+_(.+)', folder_name)
        if not match:
            continue
        
        title_from_folder = match.group(1)
        
        # Ищем соответствующий URL в documentation.json
        found_url = title_to_url.get(title_from_folder)
        
        if found_url:
            url_to_folder[found_url] = folder
            folder_to_url[folder_name] = found_url
            matched += 1
            # print(f"  ✓ {folder_name[:50]:50s} -> {found_url}")
        else:
            unmatched += 1
            print(f"  ⚠️  {folder_name[:50]:50s} -> URL не найден в documentation.json")
    
    print(f"\n📊 Сопоставлено папок: {matched}")
    print(f"   Не сопоставлено: {unmatched}")
    return url_to_folder, folder_to_url

def reorganize_folders(pages_dir, json_file='documentation.json', dry_run=True):
    """
    Реорганизует папки в иерархическую структуру
    
    Args:
        pages_dir: Директория с папками страниц
        json_file: Путь к documentation.json
        dry_run: Если True - только показывает что будет сделано, не меняет файлы
    """
    url_to_folder, folder_to_url = build_hierarchy_map(pages_dir, json_file)
    
    # Строим иерархию: определяем для каждого URL его родителя
    hierarchy = {}  # url -> (folder, parent_url, depth)
    
    print("\n🔗 Определяю иерархические связи...")
    for url, folder in url_to_folder.items():
        depth, parent_url = get_url_depth_and_parent(url)
        hierarchy[url] = {
            'folder': folder,
            'parent_url': parent_url,
            'depth': depth,
            'children': []
        }
        # print(f"  {folder.name[:40]:40s} depth={depth} parent={parent_url if parent_url else 'None'}")
    
    # Заполняем список детей для каждого родителя
    for url, info in hierarchy.items():
        if info['parent_url'] and info['parent_url'] in hierarchy:
            hierarchy[info['parent_url']]['children'].append(url)
    
    # Группируем по уровням (для удобства обработки)
    by_depth = {}
    for url, info in hierarchy.items():
        depth = info['depth']
        if depth not in by_depth:
            by_depth[depth] = []
        by_depth[depth].append((url, info))
    
    print(f"\n📊 Распределение по уровням:")
    for depth in sorted(by_depth.keys()):
        print(f"  Уровень {depth}: {len(by_depth[depth])} папок")
    
    # Планируем перемещения (от глубоких к верхним, чтобы не было конфликтов)
    moves = []
    
    print("\n📋 Планирую перемещения...")
    for depth in sorted(by_depth.keys(), reverse=True):
        for url, info in by_depth[depth]:
            parent_url = info['parent_url']
            
            # Если есть родитель и он найден
            if parent_url and parent_url in url_to_folder:
                parent_folder = url_to_folder[parent_url]
                current_folder = info['folder']
                
                # Новый путь: внутри родительской папки
                new_folder_path = parent_folder / current_folder.name
                
                # Проверяем, нужно ли перемещать
                if current_folder.parent != parent_folder:
                    moves.append({
                        'from': current_folder,
                        'to': new_folder_path,
                        'url': url,
                        'parent_url': parent_url
                    })
                    print(f"  📦 {current_folder.name[:40]:40s} -> {parent_folder.name}/{current_folder.name}")
    
    print(f"\n📊 Всего перемещений: {len(moves)}")
    
    if not moves:
        print("✅ Все папки уже в правильной иерархии!")
        return
    
    if dry_run:
        print("\n⚠️  Режим DRY RUN - файлы не будут перемещены")
        print("   Запустите с --apply для применения изменений")
        return
    
    # Применяем перемещения
    print("\n🚀 Применяю перемещения...")
    moved = 0
    errors = 0
    
    for move in moves:
        try:
            src = move['from']
            dst = move['to']
            
            # Проверяем что источник существует
            if not src.exists():
                print(f"  ⚠️  Пропускаю (не существует): {src.name}")
                continue
            
            # Проверяем что цель не существует
            if dst.exists():
                print(f"  ⚠️  Пропускаю (уже существует): {dst}")
                continue
            
            # Перемещаем
            shutil.move(str(src), str(dst))
            moved += 1
            print(f"  ✓ Перемещено: {src.name} -> {dst.parent.name}/{dst.name}")
            
        except Exception as e:
            errors += 1
            print(f"  ❌ Ошибка при перемещении {move['from'].name}: {e}")
    
    print(f"\n{'='*60}")
    print(f"✅ Реорганизация завершена!")
    print(f"   Перемещено: {moved}")
    print(f"   Ошибок: {errors}")
    print(f"{'='*60}")

if __name__ == '__main__':
    import argparse
    
    parser = argparse.ArgumentParser(description='Реорганизация папок в иерархическую структуру')
    parser.add_argument('--pages-dir', type=str, default='pages',
                       help='Директория с папками страниц (по умолчанию: pages)')
    parser.add_argument('--json', type=str, default='documentation.json',
                       help='Путь к documentation.json (по умолчанию: documentation.json)')
    parser.add_argument('--apply', action='store_true',
                       help='Применить изменения (по умолчанию: только показать план)')
    
    args = parser.parse_args()
    
    print("🗂️  Реорганизация папок документации\n")
    reorganize_folders(args.pages_dir, args.json, dry_run=not args.apply)
