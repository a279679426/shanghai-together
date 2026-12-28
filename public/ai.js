(() => {
  const box = document.getElementById('ai-discovery'); if (!box) return;
  const form=box.querySelector('form'), input=box.querySelector('textarea'), output=box.querySelector('[data-ai-output]'), status=box.querySelector('[data-ai-status]'), submit=form.querySelector('button[type=submit]');
  const esc=v=>String(v??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
  const labels={name:'活动',start:'开始时间',end:'结束时间',district:'区域',location:'地点',category:'兴趣',price:'费用',note:'原文说明',audience:'参与对象',precision:'时间精度'};
  const url=v=>{try{const u=new URL(v);return u.protocol==='https:'?u.href:'#'}catch{return '#'}};
  fetch('/api/ai/status',{cache:'no-store'}).then(r=>r.ok?r.json():Promise.reject()).then(s=>{status.textContent=s.configured?'DeepSeek 已配置 · 不用登录':'DeepSeek 待配置 · 普通搜索正常可用';}).catch(()=>{status.textContent='AI 连接暂不可用 · 普通搜索正常可用'});
  box.querySelectorAll('[data-ai-example]').forEach(b=>b.addEventListener('click',()=>{input.value=b.dataset.aiExample;input.focus()}));
  form.addEventListener('submit',async e=>{
    e.preventDefault();const query=input.value.trim();if(!query)return;
    submit.disabled=true;submit.textContent='正在核对活动…';output.textContent='正在理解你的要求，并从已收录的活动中查找。';
    try {
      const response=await fetch('/api/ai/recommend',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({query}),signal:AbortSignal.timeout(40000)});
      const result=await response.json();if(!response.ok)throw new Error(result.message||'AI 暂时无法回答，请使用下方普通搜索。');
      status.textContent=`DeepSeek · ${result.model||'当前活动库'}`;
      const p=result.plan;
      const plan=p?`<p class="ai-understanding"><strong>AI 理解的要求，请核对：</strong>${esc(p.requirements.join('；'))}${p.dateFrom?` · ${esc(p.dateFrom)} 至 ${esc(p.dateTo||'未指定')}`:''}${p.maxPrice!==null?` · ${esc(p.maxPrice)} 元以内`:''}${p.districts.length?` · ${esc(p.districts.join('、'))}`:''}</p>`:'';
      output.innerHTML=plan+(result.matches?.length?`<p>以下来自现有活动库，资料核对时间：${esc(result.checkedAt)}。仍需到原站确认。</p><div class="ai-results">${result.matches.map(m=>`<article class="ai-result"><span>${esc(m.event.category)} · ${esc(m.event.district)}</span><h3>${esc(m.event.name)}</h3><p>${esc(m.event.start)} · ${esc(m.event.price)}</p><ul>${m.evidence.map(v=>`<li>${esc(labels[v.field]||v.field)}依据：“${esc(v.quote)}”</li>`).join('')}</ul><p class="ai-unknown">待确认：${esc([...new Set([...m.unknown,...m.verification])].join('；'))}</p><a href="${url(m.event.url)}" target="_blank" rel="noopener noreferrer">查看原始活动 ↗</a></article>`).join('')}</div>`:'<p>现有资料中没有找到能核验且符合这些条件的活动。可以放宽日期、区域或预算，再找一次。</p>');
    } catch(error) {output.textContent=error.name==='TimeoutError'?'模型响应超时，请稍后再试。':error.message;}
    finally{submit.disabled=false;submit.textContent='让 AI 帮我找'}
  });
})();
