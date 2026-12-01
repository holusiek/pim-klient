(() => {
  const $ = (selector, root = document) => root.querySelector(selector);
  const $$ = (selector, root = document) => [...root.querySelectorAll(selector)];
  const escapeHtml = (value) => String(value ?? "").replace(/[&<>'"]/g, (char) => ({'&':'&amp;','<':'&lt;','>':'&gt;',"'":'&#39;','"':'&quot;'}[char]));
  async function api(url, options = {}) {
    const response = await fetch(url, {...options, headers: {'X-CSRF-Token': $('meta[name="csrf-token"]')?.content || '', ...options.headers}});
    const result = await response.json();
    if (!response.ok || result.ok === false) throw new Error(result.message || 'Operacja nie powiodła się.');
    return result;
  }
  async function waitForJob(start) {
    if (!start.created) throw new Error('Inna operacja jest już w toku. Sprawdź Historię i poczekaj na jej zakończenie. Nie uruchomiono nowego zadania.');
    for (let i = 0; i < 300; i++) {
      const job = await api(`/api/jobs/${encodeURIComponent(start.job_id)}`);
      if (job.state === 'done') return job.result;
      if (['failed', 'interrupted'].includes(job.state)) throw new Error(job.result?.message || 'Operacja została przerwana. Sprawdź Historię.');
      await new Promise(resolve => setTimeout(resolve, 2000));
    }
    throw new Error('Operacja nadal działa w tle. Postęp i wynik znajdziesz w Historii — nie uruchamiaj jej ponownie.');
  }

  const toastStack = $('[data-toast-stack]');
  function showToast(title, message, type = 'success') {
    const toast = document.createElement('div');
    toast.className = `toast ${type}`;
    toast.innerHTML = `<svg><use href="#${type === 'error' ? 'i-alert' : 'i-check'}"/></svg><div><strong>${escapeHtml(title)}</strong><span>${escapeHtml(message)}</span></div><button aria-label="Zamknij">×</button>`;
    toastStack.append(toast);
    const close = () => { toast.classList.add('leaving'); setTimeout(() => toast.remove(), 240); };
    $('button', toast).addEventListener('click', close);
    setTimeout(close, 5200);
  }

  const modalRoot = $('[data-modal]');
  const modalContent = $('[data-modal-content]');
  function openModal(html) {
    modalContent.innerHTML = html;
    modalRoot.hidden = false;
    document.body.style.overflow = 'hidden';
  }
  function closeModal() {
    modalRoot.hidden = true;
    document.body.style.overflow = '';
  }
  $('[data-modal-close]')?.addEventListener('click', closeModal);
  modalRoot?.addEventListener('click', (event) => { if (event.target === modalRoot) closeModal(); });
  document.addEventListener('keydown', (event) => { if (event.key === 'Escape' && !modalRoot.hidden) closeModal(); });

  $('[data-menu-toggle]')?.addEventListener('click', () => $('#sidebar')?.classList.toggle('open'));

  const globalSearch = $('[data-global-search]');
  globalSearch?.addEventListener('keydown', (event) => {
    if (event.key === 'Enter' && globalSearch.value.trim()) {
      window.location.href = `/products?q=${encodeURIComponent(globalSearch.value.trim())}`;
    }
  });
  document.addEventListener('keydown', (event) => {
    if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === 'k') {
      event.preventDefault(); globalSearch?.focus();
    }
  });

  $$('[data-import]').forEach((button) => button.addEventListener('click', async () => {
    const original = button.innerHTML;
    button.disabled = true;
    button.innerHTML = '<span class="spinner-small"></span>Sprawdzam Allegro…';
    try {
      const result = await waitForJob(await api('/api/import/allegro', { method: 'POST' }));
      showToast('Import zakończony', result.message);
      setTimeout(() => window.location.reload(), 1200);
    } catch (error) {
      showToast('Błąd importu', error.message, 'error');
    } finally {
      button.disabled = false; button.innerHTML = original;
    }
  }));

  const productChecks = $$('[data-product-checkbox]');
  const selectAll = $('[data-select-all]');
  const selectedCount = $('[data-selected-count]');
  const bulkButtons = $$('[data-open-sync]');
  const presenceButtons = $$('[data-open-presence]');
  function selectedProductIds() { return productChecks.filter((item) => item.checked).map((item) => Number(item.value)); }
  function updateSelection() {
    const count = selectedProductIds().length;
    if (selectedCount) selectedCount.textContent = count;
    bulkButtons.forEach((button) => { button.disabled = productChecks.length > 0 && count === 0; });
    presenceButtons.forEach((button) => { button.disabled = productChecks.length > 0 && count === 0; });
    if (selectAll) { selectAll.checked = count === productChecks.length && count > 0; selectAll.indeterminate = count > 0 && count < productChecks.length; }
  }
  productChecks.forEach((item) => item.addEventListener('change', updateSelection));
  selectAll?.addEventListener('change', () => { productChecks.forEach((item) => item.checked = selectAll.checked); updateSelection(); });
  updateSelection();

  const channelOptions = [
    ['empik', 'Empik'], ['erli', 'ERLI'], ['inpost', 'InPost Von Halsky'],
    ['woocommerce', 'WooCommerce'], ['sellasist', 'Sellasist']
  ];
  function syncModal(productIds) {
    if (!productIds.length) { showToast('Wybierz oferty', 'Zaznacz przynajmniej jedną ofertę.', 'error'); return; }
    openModal(`
      <p class="eyebrow">Publikacja ofert</p><h2>Synchronizuj ${productIds.length} ${productIds.length === 1 ? 'ofertę' : 'oferty'}</h2>
      <p>Wybierz kanały docelowe i rodzaj operacji. Dane źródłowe z Allegro pozostaną bez zmian.</p>
      <div class="modal-options">${channelOptions.map(([slug,name]) => `<label><input type="checkbox" value="${slug}" data-modal-channel><span class="channel-logo" style="--channel:#3e7764">${name[0]}</span><strong>${name}</strong></label>`).join('')}</div>
      <div class="modal-options"><label><input type="radio" name="modal-mode" value="update" checked><strong>Aktualizuj istniejące oferty</strong></label><label><input type="radio" name="modal-mode" value="publish"><strong>Wystaw brakujące oferty</strong></label></div>
      <div class="modal-footer"><button class="button ghost" data-cancel>Anuluj</button><button class="button primary" data-confirm-sync>Rozpocznij</button></div>`);
    $('[data-cancel]', modalContent).addEventListener('click', closeModal);
    $('[data-confirm-sync]', modalContent).addEventListener('click', () => {
      const channels = $$('[data-modal-channel]:checked', modalContent).map((item) => item.value);
      const mode = $('input[name="modal-mode"]:checked', modalContent).value;
      if (!channels.length) { showToast('Wybierz kanał', 'Zaznacz przynajmniej jeden marketplace.', 'error'); return; }
      runSync(productIds, channels, mode);
    });
  }
  bulkButtons.forEach((button) => button.addEventListener('click', () => syncModal(selectedProductIds())));
  presenceButtons.forEach((button) => button.addEventListener('click', () => presenceModal(selectedProductIds())));
  $$('[data-sync-one]').forEach((button) => button.addEventListener('click', () => syncModal([Number(button.dataset.syncOne)])));

  function presenceModal(productIds) {
    if (!productIds.length) { showToast('Wybierz oferty', 'Zaznacz przynajmniej jedną ofertę.', 'error'); return; }
    openModal(`<p class="eyebrow">Odczyt marketplace</p><h2>Sprawdź, gdzie wystawiono ${productIds.length} ${productIds.length === 1 ? 'ofertę' : 'oferty'}</h2><p>PIM wyszuka oferty po identyfikatorach ustawionych w zakładce Ustawienia. Operacja niczego nie publikuje ani nie zmienia.</p><div class="modal-options">${channelOptions.map(([slug,name]) => `<label><input type="checkbox" value="${slug}" data-presence-channel><span class="channel-logo" style="--channel:#3e7764">${name[0]}</span><strong>${name}</strong></label>`).join('')}</div><div class="modal-footer"><button class="button ghost" data-cancel>Anuluj</button><button class="button primary" data-check>Sprawdź wystawienie</button></div>`);
    $('[data-cancel]',modalContent).addEventListener('click',closeModal);
    $('[data-check]',modalContent).addEventListener('click',async()=>{
      const channels=$$('[data-presence-channel]:checked',modalContent).map(item=>item.value);
      if (!channels.length) { showToast('Wybierz kanał','Zaznacz przynajmniej jeden kanał.','error'); return; }
      openModal('<div class="progress-modal"><div class="progress-ring"></div><h2>Sprawdzamy oferty</h2><p>To operacja tylko do odczytu.</p></div>');
      try {
        const start=await api('/api/presence',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({product_ids:productIds,channels})});
        const result=await waitForJob(start);
        const errors=result.results.filter(item=>item.state==='error').length;
        modalContent.innerHTML=`<p class="eyebrow">Wynik sprawdzenia</p><h2>Sprawdzono ${result.processed} powiązań</h2><div class="result-list">${result.results.map(item=>`<div class="result-item ${item.state==='error'?'error':''}"><strong>${escapeHtml(item.channel)} · ${item.state==='present'?'Wystawiona':item.state==='missing'?'Niewystawiona':'Błąd'}</strong><p>${escapeHtml(item.message)}</p></div>`).join('')}</div><div class="modal-footer"><button class="button primary" data-finish>Gotowe</button></div>`;
        $('[data-finish]',modalContent).addEventListener('click',()=>{closeModal();window.location.reload();});
        if (errors) showToast('Część kanałów wymaga uwagi',`${errors} sprawdzeń zakończyło się błędem.`,'error');
      } catch(error) { closeModal(); showToast('Nie sprawdzono ofert',error.message,'error'); }
    });
  }

  async function runSync(productIds, channels, mode) {
    openModal('<div class="progress-modal"><div class="progress-ring"></div><h2>Sprawdzamy oferty</h2><p>Odczytujemy dane i sprawdzamy powiązania. Ten etap nie zmienia ofert na platformach.</p><a href="/history">Historia operacji</a></div>');
    try {
      const start = await api('/api/preview', {method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({product_ids:productIds,channels,mode})});
      const plan = await waitForJob(start);
      openModal(`<p class="eyebrow">Sprawdzenie przed wysłaniem</p><h2>${plan.eligible} z ${plan.processed} operacji gotowych</h2><p>Potwierdzenie ${mode === 'publish' ? 'utworzy nowe oferty' : 'nadpisze dane istniejących ofert'}: tytuły, opisy, zdjęcia, parametry, kategorię, ceny i stany. Platforma nadal może odrzucić zapis. Plan jest ważny 15 minut.</p><div class="result-list">${plan.results.map(item=>`<div class="result-item ${item.ok?'':'error'}"><div><strong>${escapeHtml(item.title)} · ${escapeHtml(item.channel)}</strong><p>${escapeHtml(item.message)}</p>${item.preview?`<details><summary>Dane do wysłania</summary><pre class="category-results">${escapeHtml(JSON.stringify(item.preview.payload,null,2))}</pre></details>`:''}</div></div>`).join('')}</div><div class="modal-footer"><button class="button secondary" data-cancel>Anuluj</button>${plan.eligible?'<button class="button primary" data-send-plan>Potwierdzam — wyślij gotowe oferty</button>':''}</div>`);
      $('[data-cancel]',modalContent).addEventListener('click',closeModal);
      $('[data-send-plan]',modalContent)?.addEventListener('click',()=>performSync(plan.plan_id));
    } catch(error) { closeModal(); showToast('Sprawdzenie przerwane',error.message,'error'); }
  }

  async function performSync(planId) {
    openModal('<div class="progress-modal"><div class="progress-ring"></div><h2>Synchronizujemy oferty</h2><p>Wysyłamy zatwierdzone dane. Możesz śledzić wynik w Historii.</p><a href="/history">Historia operacji</a></div>');
    try {
      const start = await api('/api/sync', {
        method: 'POST', headers: {'Content-Type':'application/json'},
        body: JSON.stringify({ plan_id: planId })
      });
      const result = await waitForJob(start);
      const failures = result.results.filter((item) => !item.ok).length;
      modalContent.innerHTML = `<p class="eyebrow">Wynik operacji</p><h2>${result.succeeded} z ${result.processed} operacji zakończonych</h2><p>${failures ? `${failures} operacji wymaga sprawdzenia.` : 'API potwierdziło zapis. Sprawdź prezentację oferty na platformie.'}</p><div class="result-list">${result.results.map((item) => `<div class="result-item ${item.ok ? '' : 'error'}"><svg><use href="#${item.ok ? 'i-check' : 'i-alert'}"/></svg>${escapeHtml(item.message)}</div>`).join('')}</div><div class="modal-footer"><button class="button primary" data-finish>Gotowe</button></div>`;
      $('[data-finish]', modalContent).addEventListener('click', () => { closeModal(); window.location.reload(); });
    } catch (error) {
      modalContent.innerHTML = `<p class="eyebrow">Błąd</p><h2>Nie udało się zsynchronizować</h2><p>${escapeHtml(error.message)}</p><div class="modal-footer"><button class="button secondary" data-finish>Zamknij</button></div>`;
      $('[data-finish]', modalContent).addEventListener('click', closeModal);
    }
  }

  const syncBuilder = $('[data-sync-builder]');
  if (syncBuilder) {
    const productInputs = $$('[data-sync-product]', syncBuilder);
    const channelInputs = $$('[data-sync-channel]', syncBuilder);
    const allProducts = $('[data-sync-select-all]', syncBuilder);
    const summary = $('[data-sync-summary]', syncBuilder);
    const runButton = $('[data-run-sync]', syncBuilder);
    const refresh = () => {
      const products = productInputs.filter((item) => item.checked);
      const channels = channelInputs.filter((item) => item.checked);
      runButton.disabled = !products.length || !channels.length;
      summary.textContent = products.length && channels.length
        ? `${products.length} ${products.length === 1 ? 'oferta' : 'ofert'} × ${channels.length} ${channels.length === 1 ? 'kanał' : 'kanałów'} = ${products.length * channels.length} operacji`
        : 'Wybierz co najmniej jedną ofertę i kanał';
      allProducts.checked = products.length === productInputs.length;
      allProducts.indeterminate = products.length > 0 && products.length < productInputs.length;
    };
    productInputs.concat(channelInputs).forEach((item) => item.addEventListener('change', refresh));
    allProducts.addEventListener('change', () => { productInputs.forEach((item) => item.checked = allProducts.checked); refresh(); });
    runButton.addEventListener('click', () => {
      const products = productInputs.filter((item) => item.checked).map((item) => Number(item.value));
      const channels = channelInputs.filter((item) => item.checked).map((item) => item.value);
      const mode = $('input[name="mode"]:checked', syncBuilder).value;
      runSync(products, channels, mode);
    });
    refresh();
  }

  $$('[data-test-connection]').forEach(button => button.addEventListener('click', async () => {
    button.disabled = true;
    try {
      const result = await api(`/api/integrations/${encodeURIComponent(button.dataset.testConnection)}/test`, {method: 'POST'});
      showToast('Połączenie sprawdzone', result.message);
      setTimeout(() => window.location.reload(), 1500);
    } catch (error) { showToast('Błąd połączenia', error.message, 'error'); }
    finally { button.disabled = false; }
  }));
  $('[data-categories]')?.addEventListener('click', async event => {
    const button = event.currentTarget;
    button.disabled = true;
    try {
      const result = await api(`/api/integrations/${encodeURIComponent(button.dataset.categories)}/categories`);
      const output = $('[data-categories-result]');
      output.textContent = JSON.stringify(result.data, null, 2);
      output.hidden = false;
    } catch (error) { showToast('Nie pobrano kategorii', error.message, 'error'); }
    finally { button.disabled = false; }
  });
  $$('[data-attributes]').forEach(button=>button.addEventListener('click',async()=>{
    button.disabled=true;
    const form=button.closest('form');
    try {
      const result=await api(`/api/integrations/${encodeURIComponent(button.dataset.attributes)}/attributes?category=${encodeURIComponent($('[name="category_id"]',form).value)}`);
      const output=$('[data-attributes-result]',form);
      output.textContent=JSON.stringify(result.data,null,2);
      output.hidden=false;
    } catch(error) { showToast('Nie pobrano słownika',error.message,'error'); }
    finally { button.disabled=false; }
  }));
})();
