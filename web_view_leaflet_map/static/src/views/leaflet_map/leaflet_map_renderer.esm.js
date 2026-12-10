import {session} from "@web/session";
import {useService} from "@web/core/utils/hooks";

/* global L, console, document */

const {Component, onWillStart, onMounted, onPatched, useRef} = owl;

export class MapRenderer extends Component {
    static template = "web_view_leaflet_map.MapRenderer";
    static components = {};

    /**
     * Initializes the MapRenderer component, setting up services, references, and configuration.
     */
    // eslint-disable-next-line complexity
    setup() {
        this.orm = useService("orm");
        this.action = useService("action");
        this.mapRef = useRef("mapContainer");
        this.leafletTileUrl = session["leaflet.tile_url"];
        this.leafletCopyright = session["leaflet.copyright"];

        const archAttrs = this.props.archInfo.arch.attributes;

        this.resModel = this.props.resModel;
        this.defaultZoom = parseInt(archAttrs.default_zoom, 10) || 7;
        this.maxZoom = parseInt(archAttrs.max_zoom, 10) || 19;
        this.zoomSnap = parseInt(archAttrs.zoom_snap, 10) || 1;

        this.fieldLatitude = archAttrs.field_latitude?.value;
        this.fieldLongitude = archAttrs.field_longitude?.value;
        this.fieldTitle = archAttrs.field_title?.value;
        this.fieldAddress = archAttrs.field_address?.value;
        this.fieldMarkerIconImage = archAttrs.field_marker_icon_image?.value;

        this.markerIconSizeX = parseInt(archAttrs.marker_icon_size_x?.value, 10) || 64;
        this.markerIconSizeY = parseInt(archAttrs.marker_icon_size_y?.value, 10) || 64;
        this.markerPopupAnchorX =
            parseInt(archAttrs.marker_popup_anchor_x?.value, 10) || 0;
        this.markerPopupAnchorY =
            parseInt(archAttrs.marker_popup_anchor_y?.value, 10) || -32;

        this.leafletMap = null;
        this.mainLayer = null;

        onWillStart(async () => {
            await this.initDefaultPosition();
            await this.loadRecords();
        });

        onMounted(() => {
            this.initMap();
            this.renderMarkers();
        });

        onPatched(() => {
            if (this.leafletMap) {
                this.renderMarkers();
            }
        });
    }

    /**
     * Loads records from the server based on the provided domain and fields.
     * @returns {Promise<void>}
     */
    async loadRecords() {
        const fields = this.getFields();

        try {
            // Cargar registros usando searchRead
            const records = await this.orm.searchRead(
                this.resModel,
                this.props.domain || [],
                fields,
                {
                    limit: this.props.limit || 80,
                    context: this.props.context || {},
                }
            );
            this.records = records;
        } catch (error) {
            console.error("Error loading records:", error);
            this.records = [];
        }
    }

    /**
     * Gathers the required fields for the map view.
     * @returns {any[]}
     */
    getFields() {
        const fields = new Set();

        // Required fields
        fields.add("id");
        fields.add("display_name");
        fields.add("date_localization");

        // Optional fields based on arch attributes
        if (this.fieldLatitude) fields.add(this.fieldLatitude);
        if (this.fieldLongitude) fields.add(this.fieldLongitude);
        if (this.fieldTitle) fields.add(this.fieldTitle);
        if (this.fieldAddress) fields.add(this.fieldAddress);
        if (this.fieldMarkerIconImage) fields.add(this.fieldMarkerIconImage);

        return Array.from(fields);
    }

    /**
     * Initializes the default position of the map by calling the server method.
     * @returns {Promise<void>}
     */
    async initDefaultPosition() {
        const result = await this.orm.call(
            "res.users",
            "get_default_leaflet_position",
            [this.props.resModel]
        );
        this.defaultLatLng = L.latLng(result.lat, result.lng);
    }

    /**
     * Initializes the Leaflet map in the container.
     */
    initMap() {
        const mapDiv = this.mapRef.el;
        if (!mapDiv) {
            console.error("Map container not found");
            return;
        }

        this.leafletMap = L.map(mapDiv, {
            zoomSnap: this.zoomSnap,
        }).setView(this.defaultLatLng, this.defaultZoom);

        L.tileLayer(this.leafletTileUrl, {
            maxZoom: this.maxZoom,
            attribution: this.leafletCopyright,
        }).addTo(this.leafletMap);
    }

    /**
     * Renders the markers on the map based on the loaded records.
     */
    renderMarkers() {
        if (!this.leafletMap) {
            console.warn("Map not initialized yet");
            return;
        }

        if (this.mainLayer) {
            this.leafletMap.removeLayer(this.mainLayer);
        }

        this.mainLayer = L.markerClusterGroup();
        for (const record of this.records) {
            const marker = this.prepareMarker(record);
            if (marker) {
                this.mainLayer.addLayer(marker);
            }
        }
        const bounds = this.mainLayer.getBounds();
        if (bounds.isValid()) {
            // Adapt the map's position based on the map's points
            this.leafletMap.fitBounds(bounds.pad(0.1));
        }

        this.leafletMap.addLayer(this.mainLayer);
    }

    /**
     * Prepares a Leaflet marker for the given record.
     * @param {Object} record - The record object containing marker data
     * @returns {*}
     */
    prepareMarker(record) {
        const lat = record[this.fieldLatitude];
        const lng = record[this.fieldLongitude];
        let marker = null;
        if (!lat || !lng) {
            console.debug(`Record ${record.id} has no coordinates`);
            return;
        }

        const latlng = L.latLng(lat, lng);
        if (latlng.lat !== 0 && latlng.lng !== 0) {
            const markerOptions = this.prepareMarkerOptions(record);

            marker = L.marker(latlng, markerOptions);
            const popup = L.popup().setContent(this.preparePopUpData(record));

            marker.bindPopup(popup).on("popupopen", (event) => {
                // 只在「這一次打開的這個小框」裡找內容來掛點擊事件。
                // 原本用 document.querySelector 找「整頁第一個」：開著甲的小框直接點乙的標記時，
                // 甲的小框還在收起來的動畫裡、還在頁面上，事件就掛到甲那個快消失的元素上，
                // 乙的小框點下去沒反應（2026-12-09 實測）。同一個元素只掛一次，點一下只開一次表單。
                const selector = event.popup.getElement()?.querySelector(".o_map_selector");
                if (selector && !selector.dataset.clickBound) {
                    selector.dataset.clickBound = "1";
                    selector.addEventListener("click", (ev) => {
                        ev.preventDefault();
                        this.onClickLeafletPopup(record);
                    });
                }
            });

            return marker;
        }
    }

    /**
     * Prepares the Leaflet icon for the marker using the image field.
     * @param {Object} record - The record object containing marker data
     * @returns {*}
     */
    prepareMarkerIcon(record) {
        const lastUpdate = record.date_localization || new Date().toISOString();
        const unique = lastUpdate.replace(/[^0-9]/g, "");
        const iconUrl = `/web/image?model=${this.resModel}&id=${record.id}&field=${this.fieldMarkerIconImage}&unique=${unique}`;

        return L.icon({
            iconUrl: iconUrl,
            className: "leaflet_marker_icon",
            iconSize: [this.markerIconSizeX, this.markerIconSizeY],
            popupAnchor: [this.markerPopupAnchorX, this.markerPopupAnchorY],
        });
    }

    /**
     * Prepares the options for the leaflet marker.
     * @param {Object} record - The record object containing marker data
     * @returns {{riseOnHover: Boolean, alt: (*|string), title: (*|string)}}
     */
    prepareMarkerOptions(record) {
        const title = record[this.fieldTitle] || "";
        const result = {
            title: title,
            alt: title,
            riseOnHover: true,
        };

        if (this.fieldMarkerIconImage) {
            result.icon = this.prepareMarkerIcon(record);
        }

        return result;
    }

    /**
     * Prepares the content for the leaflet popup.
     *
     * 2026-12-07（ChienYi 本地修正，上游 OCA 沒有）：原本把名稱與地址直接接進 HTML 字串交給 Leaflet，
     * 名稱裡有 HTML（例如聯絡人的名字被改成 <img onerror=...>）時，別人開地圖點到那個標記會被瀏覽器執行。
     * 改成一個一個建元素、文字用文字節點放，內容一律照字面顯示。
     * 外層的 class 與版面（粗體名稱、換行、「 - 地址」）維持原樣，點小框開表單的行為不變。
     *
     * 回傳的是「產生內容的函式」而不是元素本身：Leaflet 每次打開小框都會呼叫它、拿到一個新的元素。
     * prepareMarker 每次打開都會在小框上掛一次點擊事件；重複用同一個元素的話事件會越掛越多，
     * 開第 N 次時點一下會開 N 次表單（原本給 HTML 字串時每次都重建，所以沒有這個問題）。
     * @param {Object} record - The record object containing marker data
     * @returns {Function} 每次呼叫回一個新的 HTMLElement
     */
    preparePopUpData(record) {
        return () => {
            const box = document.createElement("div");
            box.className = "o_map_selector";
            box.dataset.resId = record.id;
            const title = document.createElement("b");
            title.textContent = record[this.fieldTitle] || "";
            box.append(title, document.createElement("br"));
            const address = record[this.fieldAddress];
            if (address) {
                // 傳字串給 append 會建成文字節點，不會被解析成 HTML
                box.append(` - ${address}`);
            }
            return box;
        };
    }

    /**
     * Handles click on the leaflet popup to open the record form view.
     * @param {Object} record - The record object containing marker data
     */
    onClickLeafletPopup(record) {
        this.action.doAction({
            type: "ir.actions.act_window",
            res_model: this.resModel,
            res_id: record.id,
            views: [[false, "form"]],
            target: "current",
        });
    }
}
