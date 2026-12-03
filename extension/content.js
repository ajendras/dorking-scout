/**
 * Dork Scout Content Script
 * Runs lightweight detection on every page and updates the extension badge.
 * Detection signatures are kept in sync with popup.js and the Python backend.
 */

const SIGNATURES = {
    "Stripe": [/stripe\.com|checkout\.stripe/i, /Powered by Stripe/i],
    "PayPal": [/paypal\.com|paypalobjects/i, /PayPal/i],
    "Square": [/square(up)?\.com/i, /Powered by Square/i],
    "Shopify": [/\.myshopify\.com|shopify/i, /Powered by Shopify/i],
    "WooCommerce": [/woocommerce|wc-/i],
    "WordPress": [/wp-(content|includes|json)/i, /Powered by WordPress/i],
    "React": [/react/i],
    "Cloudflare": [/cloudflare|cf-ray/i]
};

function detectTechnologies() {
    const html = document.documentElement.outerHTML || document.body.innerHTML;
    const found = new Set();
    
    Object.keys(SIGNATURES).forEach(tech => {
        for (const regex of SIGNATURES[tech]) {
            if (regex.test(html)) {
                found.add(tech);
                break;
            }
        }
    });
    
    return Array.from(found);
}

function updateBadge(detected) {
    const count = detected.length;
    if (count > 0) {
        chrome.runtime.sendMessage({
            action: "updateBadge",
            count: count.toString(),
            color: "#6f8a5e"
        });
    }
}

// Run detection when the page finishes loading
window.addEventListener('load', () => {
    const detected = detectTechnologies();
    if (detected.length > 0) {
        updateBadge(detected);
    }
});

// Also allow manual refresh from popup
chrome.runtime.onMessage.addListener((message, sender, sendResponse) => {
    if (message.action === "runDetection") {
        const detected = detectTechnologies();
        updateBadge(detected);
        sendResponse({ detected: detected });
    }
});
