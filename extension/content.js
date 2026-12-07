const browserAPI = typeof browser !== "undefined" ? browser : chrome;

const TECH_SIGNATURES = {
  "Stripe": [/stripe\.com|checkout\.stripe|Powered by Stripe|StripeCheckout/i],
  "PayPal": [/paypal\.com|paypalobjects|PayPal\.Checkout|paypal-express/i],
  "Square": [/squareup\.com|square\.com|Powered by Square/i],
  "Shopify": [/powered by shopify|myshopify\.com|cdn\.shopify\.com|Shopify\.Checkout|shopify-theme/i],
  "WooCommerce": [/woocommerce|wc-.*\.js|woocommerce-|Powered by WooCommerce/i],
  "WordPress": [/wp-content|wp-includes|wordpress|Powered by WordPress/i],
  "React": [/react\.js|react-dom|react-/i],
  "Braintree": [/braintree|braintreepayments/i],
  "PrestaShop": [/prestashop|PrestaShop/i],
  "Cloudflare": [/cloudflare|cf-ray|__cfduid/i],
  "Laravel": [/laravel|laravel-mix/i],
  "Magento": [/magento|mage-/i],
  "Drupal": [/drupal/i],
  "Books": [/bookshop|online bookstore|book shop/i],
  "Shoes": [/running shoes|sneakers|footwear|sneaker store/i]
};

function detectTechnologies() {
  let html = '';
  try {
    html = document.documentElement.outerHTML || document.body.innerHTML || '';
  } catch (e) {
    html = document.body ? document.body.innerHTML : '';
  }
  if (!html) return [];
  const detected = new Set();
  const lower = html.toLowerCase();
  for (const [tech, patterns] of Object.entries(TECH_SIGNATURES)) {
    for (const regex of patterns) {
      if (regex.test(lower)) {
        detected.add(tech);
        break;
      }
    }
  }
  return Array.from(detected);
}

browserAPI.runtime.onMessage.addListener((request, sender, sendResponse) => {
  if (request.action === "getDetectedTech") {
    const techs = detectTechnologies();
    sendResponse({ success: true, techs: techs });
    return true;
  }
});

console.log('%cDork Scout content script ready (Firefox + Chrome compatible)', 'color:#6f8a5e;font-size:10px');
