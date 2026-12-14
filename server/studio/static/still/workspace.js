'use strict';
(() => {
  const one = s => document.querySelector(s);
  const all = s => [...document.querySelectorAll(s)];
  for (const link of all('.rail a')) {
    if (location.pathname === link.pathname ||
        (link.pathname !== '/admin/' && location.pathname.startsWith(link.pathname))) {
      link.setAttribute('aria-current', 'page');
      if (link.offsetLeft > innerWidth - 120) link.parentElement.scrollLeft = link.offsetLeft - 54;
    }
  }
  const headings = all('#result_list thead th').map(h => h.querySelector('.text')?.innerText.trim());
  for (const row of all('#result_list tbody tr')) {
    [...row.cells].forEach((cell, i) => {
      if (headings[i]) cell.dataset.label = headings[i];
    });
  }
  for (const section of all('#changelist-filter details')) {
    const selected = section.querySelector('.selected');
    section.open = !!selected && !!selected.previousElementSibling;
  }
  for (const copy of all('[data-copy]')) {
    copy.addEventListener('click', async () => {
      try {
        await navigator.clipboard.writeText(copy.dataset.copy);
        copy.textContent = '已复制';
      } catch {
        copy.textContent = copy.dataset.copy;
        copy.style.userSelect = 'all';
      }
    });
  }

  const route = one('.route[data-current]');
  if (route && one('#id_channel')) {
    const { current, base, relay, google, generator } = route.dataset;
    const names = {demo:'演示样片',gemini:'Google 官方',openai:'OpenAI 官方',relay:'第三方中转站'};
    const googleModel = one('#id_google_model');
    const site = one('#id_relay');
    const openai = one('#id_generator');
    const check = one('#id_confirm_live');
    const save = one('#pipeline_form [name="_save"]');
    const prepare = one('#prepare');
    one('.field-use_google').hidden = true;
    for (const input of all('#id_channel input')) {
      input.disabled = !['gemini','relay',base].includes(input.value);
    }
    function update(event) {
      const channel = one('#id_channel input:checked')?.value || base;
      const switching = channel !== current ||
        (channel === 'relay' && site.value !== relay) ||
        (channel === 'gemini' && googleModel.value !== google) ||
        (channel === 'openai' && openai.value !== generator);
      for (const key of ['gemini','openai','relay']) {
        one('.for-' + key).hidden = key !== channel;
      }
      const dest = channel === 'relay' ? (site.value ? site.selectedOptions[0].text : '请选择中转站')
        : channel === 'gemini' ? googleModel.selectedOptions[0].text
        : channel === 'openai' ? openai.value : '固定样片';
      const cost = channel === 'demo' ? '不调用付费模型。' : '后续新任务会调用真实模型，可能产生费用。';
      one('#change-preview').textContent = (switching ? names[current] + ' → ' : '') +
          names[channel] + ' · ' + dest + '。' + cost;
      one('.field-confirm_live').hidden = !switching && !one('.field-confirm_live.errors');
      if (event) check.checked = false;
      save.value = switching ? '切换到' + names[channel] : '保存配置';
      prepare.hidden = channel !== 'gemini' || current === 'gemini';
      // Never submit a leftover key from a hidden configuration.
      for (const key of ['google_key','check_google','remove_key']) {
        one('#id_' + key).disabled = channel !== 'gemini';
      }
    }
    for (const control of [one('#id_channel'),site,googleModel,openai]) {
      control.addEventListener('change',update);
    }
    update();
  }
  const protocol = one('#id_protocol');
  if (protocol) {
    const address = one('#id_base_url');
    const key = one('#id_api_key');
    const name = one('#id_generator');
    const path = document.createElement('p');
    path.className = 'help';
    path.setAttribute('aria-live','polite');
    address.closest('.form-row').append(path);
    function update() {
      const gemini = protocol.value === 'gemini';
      one('.field-bearer').hidden = !gemini;
      one('.field-size').closest('fieldset').hidden = gemini;
      const base = address.value.trim().replace(/\/+$/,'');
      address.placeholder = 'https://api.example.com/' + (gemini ? 'v1beta' : 'v1');
      path.textContent = '生图路径　' + (/^https:\/\/[^?#@]+$/.test(base) ? base : address.placeholder) +
          (gemini ? '/models/' + (name.value || '模型ID') + ':generateContent' : '/images/edits');
    }
    address.addEventListener('input', () => { key.value = ''; });
    for (const control of [address,name,protocol]) control.addEventListener('input',update);
    update();
  }
  const firstError = one('.form-row.errors');
  if (firstError) {
    for (const parent of all('details')) if (parent.contains(firstError)) parent.open = true;
    const field = firstError.querySelector('input:not([type=hidden]), textarea, select');
    field?.focus();
  }
})();
