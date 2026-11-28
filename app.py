import base64
import io
import json
import os
import re
import zipfile
from pathlib import Path

import pandas as pd
import streamlit as st
import xml.dom.minidom
import xml.etree.ElementTree as ET

# Icons are generated into icons_data.py by pack.py so the app also works when it
# is packaged into a single HTML file (stlite has no real ./files folder).
try:
    from icons_data import ICONS_B64
except Exception:  # pragma: no cover - only when the module was not generated yet
    ICONS_B64 = {}

ICON_DIR = Path("./files")
ICON_SUFFIXES = (".png", ".jpg", ".jpeg")


def load_icons():
    """Return {file_name: data-uri} from the embedded data, falling back to ./files."""
    icons = dict(ICONS_B64)
    if not icons:
        try:
            if ICON_DIR.exists():
                for path in sorted(ICON_DIR.iterdir()):
                    if path.suffix.lower() in ICON_SUFFIXES:
                        mime = "image/png" if path.suffix.lower() == ".png" else "image/jpeg"
                        encoded = base64.b64encode(path.read_bytes()).decode()
                        icons[path.name] = f"data:{mime};base64,{encoded}"
        except Exception as e:
            st.error(f"Icon loading error: {e}")
    return icons


MAX_VISIBLE_ICONS = 60


def icon_stream(data_uri):
    """Turn a base64 data URI into a BytesIO (st.markdown strips data: image sources)."""
    if not data_uri:
        return None
    try:
        _, encoded = data_uri.split(",", 1)
        return io.BytesIO(base64.b64decode(encoded))
    except Exception:
        return None


def show_icon(icon_name, width=40):
    """Render an embedded icon through st.image, which always loads data URIs."""
    data_uri = st.session_state.get('cached_icons_b64', {}).get(icon_name)
    if not data_uri:
        st.caption(f"**{icon_name}**" if icon_name else "-")
        return
    st.image(icon_stream(data_uri), width=width)


def _select_icon(state_key, icon_name):
    # on_click callback: runs before the rerun, so previews show the new icon at once.
    st.session_state[state_key] = icon_name


def style_to_dict(style):
    icon = style.get('icon_url') or style.get('icon_file') or ''
    return {
        "icon": os.path.basename(str(icon)),
        "color": style.get('color', '#FFFF00'),
        "opacity": int(style.get('opacity', 166)),
        "font_size": round(float(style.get('font_size', 1.0)), 2),
        "icon_size": round(float(style.get('icon_size', 0.5)), 2),
    }


def styles_to_json():
    return {
        "default": style_to_dict(st.session_state.default_style),
        "categories": {key: style_to_dict(value) for key, value in st.session_state.category_styles.items()},
    }


def _clean_style(entry, icons):
    """Validate one style object from an imported JSON file."""
    style = {}
    problems = []

    icon = entry.get('icon') or entry.get('icon_url') or entry.get('icon_file') or ''
    if icon:
        icon = os.path.basename(str(icon))
        if icons and icon not in icons:
            problems.append(f"unknown icon '{icon}'")
        else:
            style['icon_url'] = f"files/{icon}"

    color = entry.get('color')
    if isinstance(color, str) and re.fullmatch(r'#[0-9a-fA-F]{6}', color.strip()):
        style['color'] = color.strip()
    elif color is not None:
        problems.append(f"bad color '{color}'")

    for field, low, high, cast in (("opacity", 0, 255, int),
                                   ("font_size", 0.1, 5.0, float),
                                   ("icon_size", 0.1, 5.0, float)):
        value = entry.get(field)
        if value is None:
            continue
        try:
            style[field] = max(low, min(high, cast(value)))
        except (TypeError, ValueError):
            problems.append(f"bad {field} '{value}'")

    return style, problems


def apply_styles_json(data):
    """Merge an imported styles JSON into the session state and return a summary."""
    if not isinstance(data, dict):
        raise ValueError("the file must contain a JSON object")

    icons = set(st.session_state.cached_icons)
    problems = []
    applied = 0

    default_entry = data.get('default')
    if isinstance(default_entry, dict):
        style, issues = _clean_style(default_entry, icons)
        st.session_state.default_style.update(style)
        problems += issues
        applied += 1
    elif default_entry is not None:
        problems.append("'default' must be an object")

    categories = data.get('categories')
    if isinstance(categories, dict):
        for key, entry in categories.items():
            if not isinstance(entry, dict):
                problems.append(f"'{key}' must be an object")
                continue
            style, issues = _clean_style(entry, icons)
            problems += [f"{key}: {issue}" for issue in issues]
            merged = st.session_state.default_style.copy()
            merged.update(style)
            st.session_state.category_styles[str(key)] = merged
            applied += 1
    elif categories is not None:
        problems.append("'categories' must be an object")

    if not applied:
        raise ValueError("no 'default' or 'categories' style found")

    # Drop picker state so the newly imported icons are shown instead of the old ones.
    for key in [k for k in list(st.session_state.keys()) if k.startswith('icon_state_')]:
        del st.session_state[key]

    message = f"Imported {applied} style(s)."
    if problems:
        message += " Skipped: " + "; ".join(problems[:8])
        if len(problems) > 8:
            message += f" (and {len(problems) - 8} more)"
    return message


# Initialize session state
if 'step' not in st.session_state: st.session_state.step = 1
if 'df' not in st.session_state: st.session_state.df = None
if 'raw_files' not in st.session_state: st.session_state.raw_files = {}
if 'file_name' not in st.session_state: st.session_state.file_name = ""
if 'name_header' not in st.session_state: st.session_state.name_header = None
if 'lat_header' not in st.session_state: st.session_state.lat_header = None
if 'long_header' not in st.session_state: st.session_state.long_header = None
if 'unique_properties' not in st.session_state: st.session_state.unique_properties = []
if 'category_headers' not in st.session_state: st.session_state.category_headers = []
if 'ignored_values' not in st.session_state: st.session_state.ignored_values = {}
if 'display_properties' not in st.session_state:
    st.session_state.display_properties = {'color': '#FFFF00', 'opacity': 166, 'font_size': 1.0,
                                           'icon_url': 'files/blue-pushpin.png', 'icon_size': 0.5}
if 'category_styles' not in st.session_state: st.session_state.category_styles = {}
if 'default_style' not in st.session_state:
    st.session_state.default_style = {'color': '#FFFF00', 'opacity': 166, 'font_size': 1.0,
                                      'icon_file': 'blue-pushpin.png', 'icon_size': 0.5}
if 'cached_icons_b64' not in st.session_state:
    st.session_state.cached_icons_b64 = load_icons()
    st.session_state.cached_icons = list(st.session_state.cached_icons_b64.keys())


def reset_wizard():
    for key in ['step', 'df', 'raw_files', 'file_name', 'name_header', 'lat_header', 'long_header',
                'unique_properties', 'category_headers', 'ignored_values', 'category_styles']:
        if key in st.session_state:
            del st.session_state[key]
    st.session_state.step = 1
    st.session_state.default_style = {'color': '#FFFF00', 'opacity': 166, 'font_size': 1.0,
                                      'icon_file': 'blue-pushpin.png', 'icon_size': 0.5}


def hex_to_kml_color(hex_color, opacity=166):
    hex_color = hex_color.lstrip('#')
    r, g, b = int(hex_color[0:2], 16), int(hex_color[2:4], 16), int(hex_color[4:6], 16)
    return f"{opacity:02x}{b:02x}{g:02x}{r:02x}"


def generate_kml(target_df=None):
    df = target_df.copy() if target_df is not None else st.session_state.df.copy()

    # Filter out rows missing core coordinates/name
    df = df.dropna(subset=[st.session_state.name_header, st.session_state.lat_header, st.session_state.long_header])
    if df.empty:
        return ""

    kml = ET.Element('kml', xmlns="http://earth.google.com/kml/2.2")
    document = ET.SubElement(kml, 'Document')

    def create_placemark(parent, row, category_header=None, category_value=None):
        placemark = ET.SubElement(parent, 'Placemark')
        ET.SubElement(placemark, 'name').text = str(row[st.session_state.name_header])

        if st.session_state.unique_properties:
            desc_parts = []
            for prop in st.session_state.unique_properties:
                if prop in row and pd.notna(row[prop]):
                    desc_parts.append(f"{prop}: {str(row[prop])}")
            if desc_parts:
                ET.SubElement(placemark, 'description').text = '<br/>'.join(desc_parts)

        style_to_use = st.session_state.default_style.copy()
        if category_header and category_value:
            style_key = f"{category_header}::{category_value}"
            if style_key in st.session_state.category_styles:
                style_to_use = st.session_state.category_styles[style_key]

        style = ET.SubElement(placemark, 'Style')
        label_style = ET.SubElement(style, 'LabelStyle')
        kml_color = hex_to_kml_color(style_to_use['color'], style_to_use['opacity'])
        ET.SubElement(label_style, 'color').text = kml_color
        ET.SubElement(label_style, 'scale').text = str(style_to_use['font_size'])

        icon_style = ET.SubElement(style, 'IconStyle')
        ET.SubElement(icon_style, 'scale').text = str(style_to_use['icon_size'])
        icon = ET.SubElement(icon_style, 'Icon')

        icon_href = style_to_use.get('icon_url', style_to_use.get('icon_file', ''))
        if not icon_href.startswith('files/'):
            icon_href = f"files/{os.path.basename(icon_href)}"
        ET.SubElement(icon, 'href').text = icon_href

        hotspot = ET.SubElement(icon_style, 'hotSpot')
        hotspot.set('x', '0.5')
        hotspot.set('y', '0')
        hotspot.set('xunits', 'fraction')
        hotspot.set('yunits', 'fraction')

        point = ET.SubElement(placemark, 'Point')
        ET.SubElement(point, 'extrude').text = '1'
        coords = f"{row[st.session_state.long_header]},{row[st.session_state.lat_header]},0"
        ET.SubElement(point, 'coordinates').text = coords

    if st.session_state.category_headers:
        for category_header in st.session_state.category_headers:
            category_folder = ET.SubElement(document, 'Folder')
            ET.SubElement(category_folder, 'name').text = category_header
            ET.SubElement(category_folder, 'open').text = '1'
            folder_style = ET.SubElement(category_folder, 'Style')
            list_style = ET.SubElement(folder_style, 'ListStyle')
            ET.SubElement(list_style, 'listItemType').text = 'check'
            ET.SubElement(list_style, 'bgColor').text = '00ffffff'

            if category_header in df.columns:
                unique_values = df[category_header].dropna().unique()
                for value in unique_values:
                    if category_header in st.session_state.ignored_values and value in st.session_state.ignored_values[
                        category_header]:
                        continue
                    value_folder = ET.SubElement(category_folder, 'Folder')
                    ET.SubElement(value_folder, 'name').text = str(value)
                    ET.SubElement(value_folder, 'open').text = '1'
                    subfolder_style = ET.SubElement(value_folder, 'Style')
                    sublist_style = ET.SubElement(subfolder_style, 'ListStyle')
                    ET.SubElement(sublist_style, 'listItemType').text = 'check'
                    ET.SubElement(sublist_style, 'bgColor').text = '00ffffff'

                    matching_rows = df[df[category_header] == value]
                    for _, row in matching_rows.iterrows():
                        create_placemark(value_folder, row, category_header, value)
    else:
        for _, row in df.iterrows():
            create_placemark(document, row)

    rough_string = ET.tostring(kml, encoding='utf-8')
    reparsed = xml.dom.minidom.parseString(rough_string)
    return reparsed.toprettyxml(indent="  ", encoding='utf-8').decode('utf-8')


def update_sidebar():
    st.sidebar.title("📍 Excel to KML Wizard")
    if st.session_state.df is not None:
        st.sidebar.markdown(f"**Files:** {len(st.session_state.raw_files)} uploaded")
        st.sidebar.markdown(f"**Total Rows:** {len(st.session_state.df)}")

        if st.session_state.name_header: st.sidebar.markdown(f"**Name:** {st.session_state.name_header}")
        if st.session_state.lat_header: st.sidebar.markdown(f"**Latitude:** {st.session_state.lat_header}")
        if st.session_state.long_header: st.sidebar.markdown(f"**Longitude:** {st.session_state.long_header}")
        if st.session_state.category_headers: st.sidebar.markdown(
            f"**Categories:** {', '.join(st.session_state.category_headers)}")

    if st.sidebar.button("🔄 Reset Wizard"):
        reset_wizard()
        st.rerun()


update_sidebar()
st.title("📍 Excel to KML Converter")

# ================= STEP 1: MULTIPLE UPLOAD =================
if st.session_state.step == 1:
    st.header("Step 1: Upload Excel File(s)")
    uploaded_files = st.file_uploader("Choose Excel files (Same format)", type=['xlsx', 'xls'],
                                      accept_multiple_files=True)

    if uploaded_files:
        st.session_state.raw_files = {}
        for file in uploaded_files:
            st.session_state.raw_files[file.name] = pd.read_excel(file)

        # Combine just for the wizard menus (so all column names and categories are available)
        st.session_state.df = pd.concat(list(st.session_state.raw_files.values()), ignore_index=True)
        st.session_state.file_name = f"{len(uploaded_files)} files"

        st.success(f"Loaded {len(uploaded_files)} files successfully.")
        st.dataframe(st.session_state.df.head())
        if st.button("Next →"):
            st.session_state.step = 2
            st.rerun()

elif st.session_state.step == 2:
    st.header("Step 2: Select Name, Latitude, and Longitude Headers")
    cols = [""] + st.session_state.df.columns.tolist()
    name_idx = cols.index(st.session_state.name_header) if st.session_state.name_header in cols else 0
    lat_idx = cols.index(st.session_state.lat_header) if st.session_state.lat_header in cols else 0
    long_idx = cols.index(st.session_state.long_header) if st.session_state.long_header in cols else 0

    st.session_state.name_header = st.selectbox("Name Header", cols, index=name_idx)
    st.session_state.lat_header = st.selectbox("Latitude Header", cols, index=lat_idx)
    st.session_state.long_header = st.selectbox("Longitude Header", cols, index=long_idx)

    selected = [st.session_state.name_header, st.session_state.lat_header, st.session_state.long_header]
    if "" in selected:
        st.error("Please select all three headers")
    elif len(set(selected)) != 3:
        st.error("All three headers must be different")

    col1, col2 = st.columns(2)
    if col1.button("← Back"): st.session_state.step = 1; st.rerun()
    if col2.button("Next →") and "" not in selected and len(set(selected)) == 3: st.session_state.step = 3; st.rerun()

elif st.session_state.step == 3:
    st.header("Step 3: Select Unique Properties")
    excluded = [st.session_state.name_header, st.session_state.lat_header, st.session_state.long_header]
    available = [col for col in st.session_state.df.columns if
                 col not in excluded and col not in st.session_state.unique_properties]

    col1, col2 = st.columns(2)
    with col1:
        st.subheader("Available Properties")
        for prop in available:
            if st.button(f"➡️ {prop}", key=f"add_prop_{prop}"):
                st.session_state.unique_properties.append(prop)
                st.rerun()
    with col2:
        st.subheader("Selected Properties")
        for i, prop in enumerate(st.session_state.unique_properties):
            cols = st.columns([3, 1, 1, 1])
            cols[0].write(f"{i + 1}. {prop}")
            if i > 0 and cols[1].button("↑", key=f"up_prop_{i}"):
                props = st.session_state.unique_properties
                props[i - 1], props[i] = props[i], props[i - 1]
                st.rerun()
            if i < len(st.session_state.unique_properties) - 1 and cols[2].button("↓", key=f"down_prop_{i}"):
                props = st.session_state.unique_properties
                props[i + 1], props[i] = props[i], props[i + 1]
                st.rerun()
            if cols[3].button("✕", key=f"remove_prop_{i}"):
                st.session_state.unique_properties.pop(i)
                st.rerun()

    c1, c2 = st.columns(2)
    if c1.button("← Back"): st.session_state.step = 2; st.rerun()
    if c2.button("Next →"): st.session_state.step = 4; st.rerun()

elif st.session_state.step == 4:
    st.header("Step 4: Select Category Headers")
    excluded = [st.session_state.name_header, st.session_state.lat_header,
                st.session_state.long_header] + st.session_state.unique_properties
    available = [col for col in st.session_state.df.columns if
                 col not in excluded and col not in st.session_state.category_headers]

    col1, col2 = st.columns(2)
    with col1:
        st.subheader("Available Headers")
        for header in available:
            if st.button(f"➡️ {header}", key=f"add_cat_{header}"): st.session_state.category_headers.append(
                header); st.rerun()
    with col2:
        st.subheader("Selected Categories")
        for idx, header in enumerate(st.session_state.category_headers):
            cols = st.columns([3, 1, 1, 1])
            cols[0].write(f"{idx + 1}. {header}")
            if idx > 0 and cols[1].button("↑", key=f"up_cat_{idx}"):
                cats = st.session_state.category_headers
                cats[idx - 1], cats[idx] = cats[idx], cats[idx - 1]
                st.rerun()
            if idx < len(st.session_state.category_headers) - 1 and cols[2].button("↓", key=f"down_cat_{idx}"):
                cats = st.session_state.category_headers
                cats[idx + 1], cats[idx] = cats[idx], cats[idx + 1]
                st.rerun()
            if cols[3].button("✕", key=f"remove_cat_{idx}"): st.session_state.category_headers.pop(idx); st.rerun()

    c1, c2 = st.columns(2)
    if c1.button("← Back"): st.session_state.step = 3; st.rerun()
    if c2.button("Next →"): st.session_state.step = 5; st.rerun()

elif st.session_state.step == 5:
    st.header("Step 5: Configure Ignored Values")
    for cat_header in st.session_state.category_headers:
        st.subheader(f"Ignore values in '{cat_header}'")
        unique_values = st.session_state.df[cat_header].dropna().unique().tolist()
        if cat_header not in st.session_state.ignored_values:
            st.session_state.ignored_values[cat_header] = []
        for val in unique_values:
            is_ignored = val in st.session_state.ignored_values[cat_header]
            if st.checkbox(str(val), value=is_ignored, key=f"ignore_{cat_header}_{val}"):
                if val not in st.session_state.ignored_values[cat_header]: st.session_state.ignored_values[
                    cat_header].append(val)
            else:
                if val in st.session_state.ignored_values[cat_header]: st.session_state.ignored_values[
                    cat_header].remove(val)

    c1, c2 = st.columns(2)
    if c1.button("← Back"): st.session_state.step = 4; st.rerun()
    if c2.button("Next →"): st.session_state.step = 6; st.rerun()

# ================= STEP 6: DIALOG PERFORMANCE =================
elif st.session_state.step == 6:
    st.header("Step 6: Configure Display Properties")

    if 'cached_category_data' not in st.session_state:
        st.session_state.cached_category_data = {
            header: st.session_state.df[header].dropna().unique().tolist()
            for header in st.session_state.category_headers
        }

    def visual_icon_picker(key_prefix, default_icon):
        """Icon chooser. Uses no wrapper columns: Streamlit allows only one nesting level."""
        state_key = f"icon_state_{key_prefix}"
        if state_key not in st.session_state:
            st.session_state[state_key] = default_icon

        icons = list(st.session_state.cached_icons)
        current = st.session_state.get(state_key) or default_icon
        if icons and current not in icons:
            current = icons[0]

        st.caption(f"Selected icon: **{current}**")
        show_icon(current, width=48)

        if not icons:
            st.warning("No icons embedded and none found in ./files/")
            return current

        query = st.text_input("Find an icon", key=f"icon_filter_{key_prefix}",
                              placeholder="Type part of a name, e.g. airport, park, museum")
        matches = [name for name in icons if query.strip().lower() in name.lower()]
        if not matches:
            st.caption("No icon matches that text.")
        else:
            if len(matches) > MAX_VISIBLE_ICONS:
                st.caption(f"Showing {MAX_VISIBLE_ICONS} of {len(matches)} matches - refine the text to see the rest.")
            grid = st.columns(6)
            for i, name in enumerate(matches[:MAX_VISIBLE_ICONS]):
                with grid[i % 6]:
                    show_icon(name, width=32)
                    st.button(name, key=f"pick_{key_prefix}_{name}", help=name,
                              on_click=_select_icon, args=(state_key, name))
        return st.session_state.get(state_key, current)


    @st.dialog("🎨 Edit Default Style")
    def edit_default_style_dialog():
        style = st.session_state.default_style

        if st.session_state.cached_icons:
            curr_icon = os.path.basename(style.get('icon_url', 'blue-pushpin.png'))
            selected_icon = visual_icon_picker("def", curr_icon)
            style['icon_url'] = f"files/{selected_icon}"
        else:
            style['icon_url'] = st.text_input("Icon URL", style.get('icon_url', ''))

        col1, col2 = st.columns(2)
        with col1:
            style['color'] = st.color_picker("Label Color", style.get('color', '#FFFF00'))
            style['opacity'] = st.slider("Label Opacity", 0, 255, int(style.get('opacity', 166)))
        with col2:
            style['font_size'] = st.number_input("Font Scale", 0.1, 5.0,
                                                 float(style.get('font_size', 1.0)), step=0.1)
            style['icon_size'] = st.number_input("Icon Scale", 0.1, 5.0,
                                                 float(style.get('icon_size', 0.5)), step=0.1)

        if st.button("💾 Apply Default Changes", type="primary"):
            st.rerun()


    @st.dialog("🎨 Edit Category Style")
    def edit_category_style_dialog(style_key, cat, val):
        style = st.session_state.category_styles.get(style_key, st.session_state.default_style.copy())
        st.caption(f"**{cat}**: {val}")

        if st.session_state.cached_icons:
            b_icon = os.path.basename(style.get('icon_url', 'blue-pushpin.png'))
            new_icon = visual_icon_picker(f"cat_{style_key}", b_icon)
            final_icon_url = f"files/{new_icon}"
        else:
            final_icon_url = st.text_input("Icon URL", style.get('icon_url', ''), key=f"i_{style_key}")

        fcol1, fcol2 = st.columns(2)
        with fcol1:
            new_color = st.color_picker("Color", style.get('color', '#FFFF00'), key=f"c_{style_key}")
            new_opac = st.slider("Opacity", 0, 255, int(style.get('opacity', 166)), key=f"o_{style_key}")
        with fcol2:
            new_font = st.number_input("Font Scale", 0.1, 5.0, float(style.get('font_size', 1.0)),
                                       step=0.1, key=f"f_{style_key}")
            new_isize = st.number_input("Icon Scale", 0.1, 5.0, float(style.get('icon_size', 0.5)),
                                        step=0.1, key=f"s_{style_key}")

        if st.button("💾 Save Style for this Category", key=f"save_{style_key}", type="primary"):
            st.session_state.category_styles[style_key] = {
                'color': new_color, 'opacity': new_opac, 'font_size': new_font,
                'icon_url': final_icon_url, 'icon_size': new_isize
            }
            st.rerun()


    st.subheader("Default Style (All Placemarks)")
    col_a, col_b = st.columns([1, 4])
    if col_a.button("🎨 Edit Default Style"):
        edit_default_style_dialog()

    saved_def_icon = os.path.basename(st.session_state.default_style.get('icon_url', 'blue-pushpin.png'))
    with col_b:
        show_icon(saved_def_icon, width=28)
        st.caption(f"Icon: {saved_def_icon} · Color: {st.session_state.default_style.get('color')} · "
                   f"Font scale: {st.session_state.default_style.get('font_size')} · "
                   f"Icon scale: {st.session_state.default_style.get('icon_size')}")

    st.divider()
    st.subheader("Category-Specific Styles (Optional)")

    if st.session_state.category_headers:
        c_col1, c_col2, c_col3 = st.columns([2, 2, 1])
        selected_cat = c_col1.selectbox("Category", st.session_state.category_headers)
        val_options = st.session_state.cached_category_data.get(selected_cat, [])


        def format_dropdown_item(val):
            if f"{selected_cat}::{val}" in st.session_state.category_styles: return f"💾 {val} (Custom)"
            return val


        selected_val = c_col2.selectbox("Value", val_options, format_func=format_dropdown_item)
        style_key = f"{selected_cat}::{selected_val}"

        if c_col3.button("🎨 Edit Specific Style", key="btn_edit_cat"):
            edit_category_style_dialog(style_key, selected_cat, selected_val)

    if st.session_state.category_styles:
        st.markdown("### Saved Category Styles")
        for s_key, style in list(st.session_state.category_styles.items()):
            cat, val = s_key.split('::', 1)
            col1, col2, col3 = st.columns([1, 4, 1])

            saved_icon_name = os.path.basename(style.get('icon_url', ''))
            with col1:
                show_icon(saved_icon_name, width=35)

            col2.markdown(f"**{cat}**: {val}")
            col2.caption(f"Color: {style.get('color', '#FFFF00')}")

            if col3.button("🗑️ Remove", key=f'remove_{s_key}'):
                del st.session_state.category_styles[s_key]
                icon_state_key = f"icon_state_cat_{s_key}"
                if icon_state_key in st.session_state: del st.session_state[icon_state_key]
                st.rerun()

    st.divider()
    st.subheader("💾 Style Presets File (JSON)")
    st.caption("Export the styles you set up, edit the JSON in any text editor, then import it back. "
               "Category keys look like Type::Park. Only the fields you provide are changed - "
               "useful on slow machines where clicking through every category is painful. "
               "make_icon_styles.py can generate a starter file from your spreadsheet categories.")

    import_result = st.session_state.pop('style_import_msg', None)
    if import_result:
        level, text = import_result
        (st.success if level == 'success' else st.error)(text)

    st.download_button(
        "⬇️ Export styles (JSON)",
        data=json.dumps(styles_to_json(), indent=2),
        file_name="icon_styles.json",
        mime="application/json",
        key="download_styles_json",
    )

    style_file = st.file_uploader("Import styles JSON", type=["json"], key="style_json_upload")
    if style_file is not None:
        signature = (style_file.name, style_file.size)
        if st.session_state.get('style_json_signature') != signature:
            st.session_state.style_json_signature = signature
            try:
                raw_styles = json.loads(style_file.getvalue().decode('utf-8-sig'))
                message = apply_styles_json(raw_styles)
            except (ValueError, UnicodeDecodeError) as e:
                st.session_state.style_import_msg = ('error', f"Import failed: {e}")
            else:
                st.session_state.style_import_msg = ('success', message)
            st.rerun()

    st.divider()
    c1, c2 = st.columns(2)
    if c1.button("← Back"): st.session_state.step = 5; st.rerun()
    if c2.button("Next →"): st.session_state.step = 7; st.rerun()

elif st.session_state.step == 7:
    st.header("Step 7: Download KML(s)")
    if 'kml_generated' not in st.session_state:
        st.session_state.kml_generated = False
        st.session_state.kml_content = None

    if not st.session_state.kml_generated:
        if st.button("Generate KML Files", type="primary"):
            with st.spinner(f"Generating {len(st.session_state.raw_files)} KML files..."):

                # Single file behavior
                if len(st.session_state.raw_files) == 1:
                    filename, df = list(st.session_state.raw_files.items())[0]
                    kml_str = generate_kml(df)
                    if kml_str:
                        st.session_state.kml_content = kml_str
                        st.session_state.dl_name = filename.rsplit('.', 1)[0] + ".kml"
                        st.session_state.dl_mime = "application/vnd.google-earth.kml+xml"
                        st.session_state.kml_generated = True

                # Multiple files behavior (ZIP)
                elif len(st.session_state.raw_files) > 1:
                    zip_buffer = io.BytesIO()
                    with zipfile.ZipFile(zip_buffer, "a", zipfile.ZIP_DEFLATED, False) as zip_file:
                        for filename, df in st.session_state.raw_files.items():
                            kml_str = generate_kml(df)
                            if kml_str:
                                kml_filename = filename.rsplit('.', 1)[0] + ".kml"
                                zip_file.writestr(kml_filename, kml_str)

                    st.session_state.kml_content = zip_buffer.getvalue()
                    st.session_state.dl_name = "kml_files.zip"
                    st.session_state.dl_mime = "application/zip"
                    st.session_state.kml_generated = True

                st.rerun()

    if st.session_state.kml_generated and st.session_state.kml_content:
        st.success("✅ Files generated successfully!")

        st.download_button(
            label=f"📥 Download {st.session_state.dl_name}",
            data=st.session_state.kml_content,
            file_name=st.session_state.dl_name,
            mime=st.session_state.dl_mime,
            key="download_kml"
        )
        if st.button("🔄 Regenerate"):
            st.session_state.kml_generated = False
            st.session_state.kml_content = None
            st.rerun()

    if st.button("← Back"):
        st.session_state.step = 6
        st.session_state.kml_generated = False
        st.session_state.kml_content = None
        st.rerun()
