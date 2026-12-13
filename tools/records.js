(() => {
  const byId = id => document.getElementById(id);
  const tables = JSON.parse(byId('snapshot').textContent);
  const schema = byId('schema'), relation = byId('relation'), search = byId('match');
  const grid = byId('data-grid'), previous = byId('prev'), next = byId('next');
  const size = 15, collator = new Intl.Collator('en', {numeric:true});
  let table, page, order, direction;
  const kinds = {r:'Table', p:'Partitioned table', partition:'Partition', v:'View', m:'Materialized view'};
  const quote = s => '"' + s.replace(/"/g, '""') + '"';
  function draw() {
    const term = search.value.toLowerCase().trim();
    const rows = table.data.filter(row => !term || row.some(v => (v ?? 'NULL').toLowerCase().includes(term)));
    if (order >= 0) {
      const numeric = /^(smallint|integer|bigint|numeric|real|double precision)/.test(table.columns[order].type);
      rows.sort((a,b) => {
        const x = a[order], y = b[order];
        if (x === null || y === null) return Number(x === null) - Number(y === null);
        return direction * (numeric ? Number(x)-Number(y) : collator.compare(x,y));
      });
    }
    const start = page*size, body = grid.tBodies[0];
    body.replaceChildren();
    for (const row of rows.slice(start,start+size)) {
      const tr = body.insertRow();
      for (const value of row) {
        const cell = tr.insertCell();
        cell.textContent = value ?? 'NULL';
        if (value === null) cell.className = 'null';
      }
    }
    if (!rows.length) {
      const td = body.insertRow().insertCell();
      td.colSpan = table.columns.length;
      td.textContent = term ? 'No matching records. Clear the filter to see all rows.' : 'This relation has no rows.';
    }
    grid.parentElement.scrollTop = 0;
    previous.disabled = !page;
    next.disabled = start + size >= rows.length;
    byId('range').textContent = (rows.length ? (start+1)+' to '+Math.min(start+size,rows.length) : '0') +
      ' of '+rows.length+' rows' + (term ? ' (filtered from '+table.data.length+')' : '');
    [...grid.tHead.rows[0].cells].forEach((th,i) => {
      th.setAttribute('aria-sort', i !== order ? 'none' : direction === 1 ? 'ascending' : 'descending');
      th.querySelector('span').textContent = i !== order ? '' : direction === 1 ? ' ↑' : ' ↓';
    });
    const keys = table.columns.filter(c => c.pk).map(c => quote(c.name));
    const sort = order < 0 ? keys.join(', ') : quote(table.columns[order].name) + (direction === 1 ? ' ASC' : ' DESC') + ' NULLS LAST';
    byId('statement').textContent = 'SELECT * FROM '+quote(table.schema)+'.'+quote(table.name)+(sort?' ORDER BY '+sort:'')+';';
  }
  function choose() {
    table = tables.find(t => t.schema === schema.value && t.name === relation.value);
    search.value = ''; order = -1; page = 0; direction = 1;
    byId('kind').textContent = kinds[table.kind];
    grid.parentElement.scrollLeft = 0;
    grid.tHead.replaceChildren();
    const tr = grid.tHead.insertRow();
    table.columns.forEach((col,i) => {
      const th = document.createElement('th'), btn = document.createElement('button');
      const type = document.createElement('small');
      th.scope = 'col';
      btn.textContent = col.name;
      type.textContent = [col.pk?'PK':'',col.fk?'FK':'',col.type].filter(Boolean).join(' · ');
      btn.append(document.createElement('span'),type);
      btn.onclick = () => { direction = order === i ? -direction : 1; order = i; page = 0; draw(); };
      th.append(btn); tr.append(th);
    });
    draw();
  }
  function populate(preferred) {
    relation.replaceChildren();
    for (const t of tables.filter(t => t.schema === schema.value))
      relation.add(new Option(t.name+' ('+t.data.length+')', t.name));
    if (preferred) relation.value = preferred;
    choose();
  }
  if (!tables.length) { byId('records').hidden = true; return; }
  for (const name of new Set(tables.map(t => t.schema))) schema.add(new Option(name,name));
  const initial = tables.find(t => t.schema === 'inventory' && t.name === 'hazardous_equipment') || tables[0];
  schema.value = initial.schema;
  populate(initial.name);
  schema.onchange = () => populate();
  relation.onchange = choose;
  search.oninput = () => { page = 0; draw(); };
  previous.onclick = () => { page--; draw(); };
  next.onclick = () => { page++; draw(); };
})();
