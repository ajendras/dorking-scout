const browserAPI = typeof browser !== "undefined" ? browser : chrome;

const BUNDLED_DORKS = {
  "Stripe": [
    {
      "pattern": '"powered by stripe"',
      "engine": "google"
    },
    {
      "pattern": '"stripe checkout"',
      "engine": "google"
    }
  ],
  "PayPal": [
    {
      "pattern": '"powered by paypal" OR "paypal checkout"',
      "engine": "google"
    }
  ],
  "Square": [
    {
      "pattern": '"powered by square"',
      "engine": "google"
    }
  ],
  "Shopify": [
    {
      "pattern": '"powered by shopify" OR ".myshopify.com"',
      "engine": "google"
    },
    {
      "pattern": 'filetype:pdf "shopify"',
      "engine": "google"
    }
  ],
  "WooCommerce": [
    {
      "pattern": '"powered by woocommerce" OR "woocommerce"',
      "engine": "google"
    }
  ],
  "BigCommerce": [
    {
      "pattern": '"powered by bigcommerce" OR ".bigcommerce.com"',
      "engine": "google"
    }
  ],
  "WordPress": [
    {
      "pattern": '"powered by wordpress"',
      "engine": "google"
    }
  ],
  "React": [
    {
      "pattern": 'react',
      "engine": "google"
    }
  ],
  "Braintree": [
    {
      "pattern": '"braintree"',
      "engine": "google"
    }
  ],
  "PrestaShop": [
    {
      "pattern": '"prestashop"',
      "engine": "google"
    }
  ],
  "Cloudflare": [
    {
      "pattern": '"cloudflare"',
      "engine": "google"
    }
  ],
  "Laravel": [
    {
      "pattern": '"laravel"',
      "engine": "google"
    }
  ],
  "Magento": [
    {
      "pattern": '"magento"',
      "engine": "google"
    }
  ],
  "Drupal": [
    {
      "pattern": '"drupal"',
      "engine": "google"
    }
  ],
  "Books": [
    {
      "pattern": 'intitle:"bookshop" OR "online books"',
      "engine": "google"
    }
  ],
  "Shoes": [
    {
      "pattern": '"running shoes" OR "sneaker store" -site:amazon.com',
      "engine": "google"
    }
  ]
};

async function getDorks(tech) {
  try {
    const controller = new AbortController();
    const timeoutId = setTimeout(() => controller.abort(), 600);
    const resp = await fetch(`http://127.0.0.1:8000/api/dorks?tech=${encodeURIComponent(tech)}`, {
      signal: controller.signal
    });
    clearTimeout(timeoutId);
    if (resp.ok) {
      const data = await resp.json();
      if (data.patterns && data.patterns.length > 0) {
        return data.patterns;
      }
    }
  } catch (err) {
    // local API unavailable - expected when running offline; fall back to bundled
  }
  return BUNDLED_DORKS[tech] || [{
    "pattern": `"${tech.toLowerCase()}"`,
    "engine": "google"
  }];
}

function copyToClipboard(text, button) {
  navigator.clipboard.writeText(text).then(() => {
    const original = button.textContent;
    button.textContent = '✓ Copied';
    button.style.backgroundColor = '#4ade80';
    setTimeout(() => {
      button.textContent = original;
      button.style.backgroundColor = '';
    }, 1400);
  }).catch(() => {
    button.textContent = 'Failed';
    setTimeout(() => {
      button.textContent = '📋 Copy';
    }, 1200);
  });
}

function openSearch(dorkPattern) {
  const query = encodeURIComponent(dorkPattern);
  const url = `https://www.google.com/search?q=${query}`;
  browserAPI.tabs.create({ url });
}

function toggleDarkMode() {
  document.body.classList.toggle('dark');
}

async function renderPopup(techs) {
  const container = document.getElementById('detected');
  const noTech = document.getElementById('no-tech');
  const status = document.getElementById('status');
  container.innerHTML = '';

  if (!techs || techs.length === 0) {
    noTech.classList.remove('hidden');
    status.textContent = 'Scan complete';
    return;
  }

  noTech.classList.add('hidden');
  status.textContent = `Detected ${techs.length} technolog${techs.length > 1 ? 'ies' : 'y'}`;

  for (const tech of techs) {
    const dorks = await getDorks(tech);
    const card = document.createElement('div');
    card.className = 'tech-card';
    card.innerHTML = `
      <div class="tech-name">
        ${tech}
        <span style="font-size:10px;background:#ede0c8;color:#3f2a1e;padding:1px 7px;border-radius:9999px;">${dorks.length}</span>
      </div>
    `;

    dorks.forEach(dork => {
      const dorkEl = document.createElement('div');
      dorkEl.className = 'dork-container';
      dorkEl.innerHTML = `
        ${dork.pattern}
        <div class="actions">
          <button class="btn-copy">📋 Copy</button>
          <button class="btn-search">🔎 Google Search</button>
        </div>
      `;
      const copyBtn = dorkEl.querySelector('.btn-copy');
      const searchBtn = dorkEl.querySelector('.btn-search');
      copyBtn.addEventListener('click', () => copyToClipboard(dork.pattern, copyBtn));
      searchBtn.addEventListener('click', () => openSearch(dork.pattern));
      card.appendChild(dorkEl);
    });
    container.appendChild(card);
  }
}

document.addEventListener('DOMContentLoaded', async () => {
  const statusEl = document.getElementById('status');
  statusEl.textContent = 'Scanning current page...';

  try {
    const tabs = await browserAPI.tabs.query({ active: true, currentWindow: true });
    if (!tabs || !tabs[0]) {
      throw new Error('No active tab');
    }
    const response = await browserAPI.tabs.sendMessage(tabs[0].id, { action: "getDetectedTech" });
    if (response && response.techs) {
      await renderPopup(response.techs);
    } else {
      await renderPopup([]);
    }
  } catch (error) {
    console.error('Popup error:', error);
    statusEl.innerHTML = `<span style="color:#9f4a3b">Could not scan page.<br>Make sure content script loaded.</span>`;
    document.getElementById('no-tech').classList.remove('hidden');
  }
});

window.toggleDarkMode = toggleDarkMode;
