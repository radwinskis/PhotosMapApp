import streamlit as st
import pandas as pd
import folium
import json
from streamlit_folium import st_folium
from datetime import datetime
from google.cloud import storage
from google.oauth2 import service_account
from collections import defaultdict

# --- Configuration ---
BUCKET_NAME = "gsl_2026_field_photos"
CSV_SITES = 'AllUniqueSites.csv'

st.set_page_config(layout="wide", page_title="Lakebed Field Explorer")

# --- 1. Authenticate with Google Cloud ---
@st.cache_resource
def get_gcs_client():
    raw_json = st.secrets["textkey"]
    key_dict = json.loads(raw_json)
    credentials = service_account.Credentials.from_service_account_info(key_dict)
    client = storage.Client(credentials=credentials, project=credentials.project_id)
    return client

client = get_gcs_client()
bucket = client.bucket(BUCKET_NAME)

# --- 2. Load Data ---
@st.cache_data(ttl=60)
def load_data():
    df_sites = pd.read_csv(CSV_SITES)
    blobs = bucket.list_blobs()
    all_photos = [blob.name for blob in blobs if blob.name.lower().endswith(('.png', '.jpg', '.jpeg'))]
    return df_sites, all_photos

df_sites, all_photos = load_data()
site_col = 'Site_ID'
lat_col = 'Latitude'
lon_col = 'Longitude'

# --- State Management ---
if 'selected_site' not in st.session_state:
    st.session_state.selected_site = "None"

def update_site_from_dropdown():
    st.session_state.selected_site = st.session_state.site_selector

# --- 3. Top Section: Map & Navigation ---
st.title("Lakebed Field Explorer")

site_list = ["None"] + df_sites[site_col].unique().tolist()
current_index = site_list.index(st.session_state.selected_site) if st.session_state.selected_site in site_list else 0

st.selectbox(
    "Select a site to view its photo timeline:", 
    site_list, 
    index=current_index, 
    key="site_selector", 
    on_change=update_site_from_dropdown
)

# --- Dynamic Centering ---
if st.session_state.selected_site != "None":
    selected_row = df_sites[df_sites[site_col] == st.session_state.selected_site].iloc[0]
    map_center = [selected_row[lat_col], selected_row[lon_col]]
    map_zoom = 13
else:
    map_center = [df_sites[lat_col].mean(), df_sites[lon_col].mean()]
    map_zoom = 9

m = folium.Map(
    location=map_center, 
    zoom_start=map_zoom,
    tiles='https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}',
    attr='Esri World Imagery'
)

for _, row in df_sites.iterrows():
    color = "red" if row[site_col] == st.session_state.selected_site else "blue"
    folium.Marker(
        location=[row[lat_col], row[lon_col]],
        tooltip=row[site_col],
        icon=folium.Icon(color=color, icon='info-sign')
    ).add_to(m)

map_data = st_folium(
    m, 
    width=1200, 
    height=450, 
    use_container_width=True, 
    returned_objects=["last_object_clicked"] 
)

if map_data.get("last_object_clicked"):
    clicked_lat = map_data["last_object_clicked"]["lat"]
    clicked_lon = map_data["last_object_clicked"]["lng"]
    clicked_site_df = df_sites[(df_sites[lat_col] == clicked_lat) & (df_sites[lon_col] == clicked_lon)]
    
    if not clicked_site_df.empty:
        new_site = clicked_site_df.iloc[0][site_col]
        if new_site != st.session_state.selected_site:
            st.session_state.selected_site = new_site
            st.rerun()

# --- 4. Bottom Section: Timeline Photo Gallery ---
st.markdown("---")
st.subheader("📸 Photo Timeline Gallery")

if st.session_state.selected_site == "None":
    st.info("Select a site on the map or from the dropdown above to view its timeline.")
else:
    st.write(f"### Exploring Site: **{st.session_state.selected_site}**")
    
    site_photos = []
    for full_blob_name in all_photos:
        base_name = full_blob_name.split('/')[-1] 
        
        if base_name.startswith(f"{st.session_state.selected_site}-"):
            remainder = base_name[len(st.session_state.selected_site):].strip('-')
            date_str = remainder.split('-')[0]
            
            # --- DATE TYPO ARMOR ---
            # 1. Handle common internal typos (like 20206 instead of 2026)
            date_str = date_str.replace('20206', '2026')
            
            # 2. Automatically drop accidental trailing zeros or letters (e.g., '060120260' -> '06012026')
            if len(date_str) > 8:
                date_str = date_str[:8]
            
            try:
                date_obj = datetime.strptime(date_str, '%m%d%Y')
                formatted_date = date_obj.strftime('%B %d, %Y')
                sort_key = date_obj 
            except ValueError:
                formatted_date = f"Date Unclear ({date_str})"
                sort_key = datetime.max 
            
            site_photos.append({
                'blob_name': full_blob_name, 
                'base_name': base_name, 
                'date': formatted_date, 
                'sort_key': sort_key
            })
    
    if not site_photos:
        st.warning("No photos found for this site.")
    else:
        site_photos.sort(key=lambda x: x['sort_key'])
            
        photos_by_date = defaultdict(list)
        for sp in site_photos:
            photos_by_date[sp['date']].append(sp)
            
        for date_key, photos_in_date in photos_by_date.items():
            st.markdown(f"#### 📅 {date_key}")
            
            cols = st.columns(3)
            for i, photo_data in enumerate(photos_in_date):
                with cols[i % 3]: 
                    blob = bucket.blob(photo_data['blob_name'])
                    image_bytes = blob.download_as_bytes()
                    
                    st.image(image_bytes, use_container_width=True, caption=photo_data['base_name'])