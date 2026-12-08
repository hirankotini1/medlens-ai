// Standalone Doctors & Hospital Staff Website Configuration -> Shared Avenqra FastAPI Backend
(function () {
    var host = window.location.hostname;
    var isLocal = (host === "localhost" || host === "127.0.0.1" || window.location.protocol === "file:");
    // Production shared Python FastAPI backend URL
    var PROD_API = "https://medlens-ai-v3ru.onrender.com";
    var PROD_PATIENT_SITE = "https://avenqra-patient.onrender.com";

    if (typeof window.__MEDLENS_API_URL__ !== "string") {
        window.__MEDLENS_API_URL__ = isLocal
            ? "http://127.0.0.1:8000"
            : (window.location.origin === PROD_API ? "" : PROD_API);
    }
    window.__PATIENT_PORTAL_URL__ = window.__PATIENT_PORTAL_URL__ || (isLocal ? "http://127.0.0.1:8001" : PROD_PATIENT_SITE);
    window.AVENQRA_PORTAL_MODE = "hospital";
})();
