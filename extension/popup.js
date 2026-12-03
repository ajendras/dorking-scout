// Dork Scout Browser Extension - Popup
// Provides dark mode (system + toggle) and copy buttons for each dork

let currentTabId = null;

const TECH_SIGNATURES = {
    "Stripe": [
        /stripe\.com|checkout\.stripe/i,
        /Powered by Stripe/i,
        /StripeCheckout/i,
        /"stripe"/i
    ],
    "PayPal": [
        /paypal\.com|paypalobjects/i,
        /PayPal Checkout|paypal-express/i,
        /PayPal/i
    ],
    "Square": [
        /squareup\.com|square\.com/i,
        /Powered by Square/i
    ],
    "Shopify": [
        /\.myshopify\.com|shopify/i,
        /Powered by Shopify/i,
        /shopify\.com/i
    ],
    "WooCommerce": [
        /woocommerce|wc-/i,
        /WooCommerce/i,
        /cart.*woocommerce/i
    ],
    "WordPress": [
        /wp-content|wp-includes|wordpress/i,
        /Powered by WordPress/i,
        /wp-json/i
    ],
    "React": [
        /react\.js|reactjs|__REACT_DEVTOOLS_GLOBAL_HOOK__/i,
        /data-reactroot/i
    ],
    "Braintree": [
        /braintree|braintreepayments/i,
        /Powered by Braintree/i
    ],
    "PrestaShop": [
        /prestashop/i,
        /Powered by PrestaShop/i
    ],
    "Cloudflare": [
        /cloudflare|cf-ray|__cfduid/i,
        /Protected by Cloudflare/i
    ]
};

const BUNDLED_DORKS = {
    "Stripe": [
        { signature: '"powered by stripe" OR "checkout.stripe.com" -site:stripe.com -site:github.com', engine: "google" },
        { signature: 'inurl:stripe intitle:checkout -inurl:(admin OR login)', engine: "google" }
    ],
    "PayPal": [
        { signature: '"paypal checkout" OR "pay with paypal" -site:paypal.com', engine: "google" },
        { signature: '"paypal checkout" OR "pay with paypal" -site:paypal.com', engine: "yandex" }
    ],
    "Square": [
        { signature: '"powered by square" OR "square online" checkout', engine: "google" }
    ],
    "Shopify": [
        { signature: '"powered by shopify" OR ".myshopify.com" -inurl:admin', engine: "google" },
        { signature: 'inurl:.myshopify.com intitle:store', engine: "duckduckgo" }
    ],
    "WooCommerce": [
        { signature: '("woocommerce" OR "wc-") (checkout OR cart) ("powered by" OR "/wc-")', engine: "google" }
    ],
    "WordPress": [
        { signature: '"powered by wordpress" OR "wp-content/themes" -site:wordpress.com', engine: "google" },
        { signature: 'inurl:wp-content intitle:wordpress', engine: "bing" }
    ],
    "React": [
        { signature: '("built with react" OR reactjs) (store OR shop)', engine: "google" }
    ],
    "Braintree": [
        { signature: '"powered by braintree" OR "braintree checkout"', engine: "google" }
    ],
    "PrestaShop": [
        { signature: '"powered by prestashop" OR prestashop (checkout OR cart)', engine: "google" }
    ],
    "Cloudflare": [
        { signature: '("protected by cloudflare" OR "cloudflare ray") -site:cloudflare.com', engine: "google" }
    ]
};

function initTailwind() {
    tailwind.config = {
        darkMode: 'class',
        content: [],
        theme: {
            extend: {}
        }
    };
}

async function getCurrentTab() {
    const tabs = await chrome.tabs.query({ active: true, currentWindow: true });
    currentTabId = tabs[0].id;
    return tabs[0];
}

async function getPageHTML(tab) {
    try {
        const injectionResults = await chrome.scripting.executeScript({
            target: { tabId: tab.id },
            func: () => document.documentElement.outerHTML || document.body.innerHTML,
        });
        return injectionResults[0]?.result || '';
    } catch (err) {
        console.warn("Could not read page HTML:", err);
        return '';
    }
}

function detectTechnologies(html) {
    const detected = new Set();
    Object.keys(TECH_SIGNATURES).forEach(tech => {
        const patterns = TECH_SIGNATURES[tech];
        for (let pattern of patterns) {
            if (pattern.test(html)) {
                detected.add(tech);
                break;
            }
        }
    });
    return Array.from(detected).sort();
}

async function fetchFreshDorks(tech) {
    try {
        const response = await fetch(
            `http://127.0.0.1:8000/api/dorks?tech=${encodeURIComponent(tech)}`,
            { method: 'GET', cache: 'no-cache' }
        );
        if (response.ok) {
            const data = await response.json();
            if (data.patterns && data.patterns.length > 0) {
                return data.patterns;
            }
        }
    } catch (e) {
        // Local server not available — fall back to bundled
    }
    return BUNDLED_DORKS[tech] || [{
        signature: `"${tech.toLowerCase()}" OR inurl:${tech.toLowerCase()} -inurl:(admin login)`,
        engine: "google"
    }];
}

function createTechCard(tech, dorkPatterns) {
    const card = document.createElement('div');
    card.className = `tech-card bg-white dark:bg-zinc-900 border border-stone-200 dark:border-zinc-700 rounded-3xl overflow-hidden shadow-sm`;

    let dorksHTML = '';
    dorkPatterns.forEach((pattern, i) => {
        const query = typeof pattern === 'string' ? pattern : pattern.signature;
        const shortQuery = query.length > 48 ? query.substring(0, 45) + '...' : query;
        
        dorksHTML += `
            <div class="dork-row group flex items-center gap-3 bg-stone-50 dark:bg-zinc-800 hover:bg-amber-50 dark:hover:bg-zinc-700 px-4 py-3 border-t border-stone-100 dark:border-zinc-700 first:border-t-0">
                <div class="flex-1 text-xs text-stone-500 dark:text-stone-400 font-medium truncate" title="${query}">
                    ${shortQuery}
                </div>
                <button onclick="copyDork(this, '${query.replace(/'/g, "\\'")}')" 
                        class="flex items-center gap-x-1 text-[10px] font-medium px-3 py-1 rounded-2xl bg-white dark:bg-zinc-700 border border-stone-300 dark:border-zinc-600 hover:border-amber-300 transition-colors">
                    📋
                </button>
                <button onclick="openGoogleDork('${query.replace(/'/g, "\\'")}')" 
                        class="flex items-center gap-x-1 text-[10px] font-medium bg-emerald-600 hover:bg-emerald-700 text-white px-4 py-1 rounded-2xl transition-colors">
                    Search
                </button>
            </div>
        `;
    });

    card.innerHTML = `
        <div class="px-5 pt-4 pb-2 flex items-center gap-x-3 border-b border-stone-100 dark:border-zinc-700">
            <div class="w-7 h-7 rounded-2xl bg-gradient-to-br from-orange-400 to-amber-600 flex items-center justify-center text-lg shadow-inner">🛠</div>
            <div class="font-semibold text-lg tracking-tight">${tech}</div>
        </div>
        <div class="divide-y divide-stone-100 dark:divide-zinc-700">
            ${dorksHTML}
        </div>
    `;
    return card;
}

window.copyDork = async function(btn, text) {
    try {
        await navigator.clipboard.writeText(text);
        
        const original = btn.innerHTML;
        btn.style.transitionDuration = '0ms';
        btn.innerHTML = '✅';
        btn.classList.add('!border-emerald-400');
        
        setTimeout(() => {
            btn.innerHTML = original;
            btn.classList.remove('!border-emerald-400');
        }, 1400);
        
        showToast('Dork copied to clipboard', false);
    } catch (err) {
        console.error(err);
        showToast('Copy failed', true);
    }
};

window.openGoogleDork = function(query) {
    const searchUrl = `https://www.google.com/search?q=${encodeURIComponent(query)}`;
    chrome.tabs.create({ url: searchUrl });
    setTimeout(() => window.close(), 400);
};

function showToast(message, isError = false) {
    const toast = document.createElement('div');
    toast.className = `toast fixed bottom-6 left-1/2 -translate-x-1/2 text-xs font-medium px-5 py-3 rounded-3xl shadow-xl z-50 flex items-center gap-x-2 ${
        isError 
            ? 'bg-red-600 text-white' 
            : 'bg-emerald-700 text-white'
    }`;
    toast.innerHTML = `
        ${isError ? '⚠️' : '📋'} 
        <span>${message}</span>
    `;
    document.body.appendChild(toast);
    
    setTimeout(() => {
        toast.style.transition = 'all 0.3s cubic-bezier(0.4, 0, 1, 1)';
        toast.style.opacity = '0';
        toast.style.transform = 'translate(-50%, 10px)';
        setTimeout(() => toast.remove(), 300);
    }, 2200);
}

function applyTheme() {
    const toggleBtn = document.getElementById('theme-toggle');
    const saved = localStorage.getItem('dorkscout_dark');
    const prefersDark = window.matchMedia('(prefers-color-scheme: dark)').matches;
    
    const shouldBeDark = saved !== null 
        ? saved === 'true' 
        : prefersDark;
    
    if (shouldBeDark) {
        document.documentElement.classList.add('dark');
    } else {
        document.documentElement.classList.remove('dark');
    }
    
    toggleBtn.innerHTML = shouldBeDark 
        ? `<span class="text-xl">☀️</span>` 
        : `<span class="text-xl">🌙</span>`;
    
    toggleBtn.addEventListener('click', () => {
        const isDarkNow = document.documentElement.classList.contains('dark');
        const nextDark = !isDarkNow;
        
        if (nextDark) {
            document.documentElement.classList.add('dark');
            localStorage.setItem('dorkscout_dark', 'true');
            toggleBtn.innerHTML = `<span class="text-xl">☀️</span>`;
        } else {
            document.documentElement.classList.remove('dark');
            localStorage.setItem('dorkscout_dark', 'false');
            toggleBtn.innerHTML = `<span class="text-xl">🌙</span>`;
        }
    });
}

async function render() {
    initTailwind();
    applyTheme();
    
    const tab = await getCurrentTab();
    const htmlContent = await getPageHTML(tab);
    const detectedTechs = detectTechnologies(htmlContent);
    
    const statusText = document.getElementById('status-text');
    const countBadge = document.getElementById('detected-count');
    const listContainer = document.getElementById('detected-list');
    const noDetection = document.getElementById('no-detection');
    
    countBadge.textContent = detectedTechs.length;
    
    if (detectedTechs.length === 0) {
        statusText.textContent = 'Nothing detected';
        statusText.className = 'text-amber-500 dark:text-amber-400';
        noDetection.classList.remove('hidden');
        listContainer.innerHTML = '';
        return;
    }
    
    statusText.textContent = `${detectedTechs.length} technology${detectedTechs.length === 1 ? '' : 's'} found`;
    statusText.className = 'text-emerald-600 dark:text-emerald-400';
    noDetection.classList.add('hidden');
    listContainer.innerHTML = '';
    
    for (const tech of detectedTechs) {
        const dorks = await fetchFreshDorks(tech);
        const cardElement = createTechCard(tech, dorks);
        listContainer.appendChild(cardElement);
    }
}

document.addEventListener('DOMContentLoaded', () => {
    render().catch(console.error);
});
