from destination_client import call_destination

from config import Config

S4_DESTINATION = Config.S4_DESTINATION

_GL_MATRIX_CACHE: list[dict] | None = None

GL_MATRIX_ODATA = "/sap/opu/odata/sap/ZFI_CDSC_OPEN_PO_GL_MATRIX_CDS/ZFI_CDSC_OPEN_PO_GL_MATRIX"


def fetch_gl_matrix() -> list[dict]:
    global _GL_MATRIX_CACHE
    if _GL_MATRIX_CACHE is not None:
        return _GL_MATRIX_CACHE

    print(f"[GLMatrix] Fetching from S4H via destination '{S4_DESTINATION}'...")
    resp = call_destination(
        destination_name=S4_DESTINATION,
        path=GL_MATRIX_ODATA,
        method="GET",
        params={"$format": "json"},
        verify_ssl=False,
    )
    resp.raise_for_status()
    rows = resp.json()["d"]["results"]

    _GL_MATRIX_CACHE = [
        {
            "zproj_type":    r.get("zproj_type", "").strip(),
            "zownership":    r.get("zownership", "").strip(),
            "zlt_keyword":   r.get("zlt_keyword", "").strip(),
            "zapplication":  r.get("zapplication", "").strip(),
            "zlicence_type": r.get("zlicence_type", "").strip(),
            "zvalue":        r.get("zvalue", "").strip(),
            "zgl_account":   r.get("zgl_account", "").strip(),
        }
        for r in rows
    ]
    print(f"[GLMatrix] Loaded ✅ ({len(_GL_MATRIX_CACHE)} rows cached)")
    return _GL_MATRIX_CACHE