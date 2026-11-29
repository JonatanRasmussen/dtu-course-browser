(function () {
  const card = document.getElementById('requirement-graph-card');
  if (!card) return;

  const toggle = document.getElementById('requirement-graph-toggle');
  const body = document.getElementById('requirement-graph-body');
  const legendEl = document.getElementById('requirement-graph-legend');
  const course = card.dataset.course;
  const url = card.dataset.url;
  let cy = null;
  let payload = null;

  const COLUMN_WIDTH = 230;
  const ROW_HEIGHT = 64;
  const BOX_GAP = 28;
  const GROUP_LABEL_SPACE = 22;

  const style = [
    { selector: 'node[label]', style: {
      'label': 'data(label)', 'text-wrap': 'wrap', 'text-max-width': 130, 'font-size': 10,
      'text-valign': 'center', 'text-halign': 'center', 'color': '#fff',
      'shape': 'round-rectangle', 'width': 140, 'height': 44, 'background-color': 'data(color)' } },
    { selector: 'node.selected', style: { 'border-width': 4, 'border-color': '#111', 'font-weight': 'bold' } },
    { selector: 'node.retired', style: { 'background-color': '#bdbdbd', 'color': '#555' } },
    { selector: 'node.inferred', style: { 'border-width': 2, 'border-style': 'dashed', 'border-color': '#333' } },
    { selector: 'node.group', style: {
      'background-color': '#f8f9fa', 'background-opacity': 0.9, 'border-width': 1, 'border-color': '#6c757d',
      'shape': 'round-rectangle', 'label': 'data(label)', 'color': '#6c757d', 'font-size': 9,
      'text-valign': 'top', 'text-halign': 'center', 'padding': 10 } },
    { selector: 'node.group.alt', style: { 'border-style': 'dashed' } },
    { selector: 'node.more-members', style: {
      'background-color': '#e9ecef', 'color': '#0d6efd', 'width': 110, 'height': 26, 'font-size': 11 } },
    { selector: 'node[more > 0]', style: {
      'label': function (n) { return n.data('label') + '\n[+' + n.data('more') + ' unlocked]'; },
      'border-width': 3, 'border-color': '#0d6efd', 'height': 54 } },
    { selector: 'edge', style: {
      'curve-style': 'bezier', 'target-arrow-shape': 'triangle', 'width': 1.5, 'line-color': '#6c757d',
      'target-arrow-color': '#6c757d' } },
    { selector: 'edge.recommended', style: { 'line-style': 'dashed' } },
    { selector: 'edge.inferred', style: { 'line-style': 'dotted' } },
  ];

  // Left-to-right layered layout. Courses nothing is required for (roots) all sit in the first column,
  // stacked vertically, and every other box sits one column right of its furthest prerequisite.
  function layout() {
    const boxIdOf = function (node) { return node.parent().nonempty() ? node.parent().id() : node.id(); };
    const boxes = {};
    cy.nodes().forEach(function (n) {
      const id = boxIdOf(n);
      boxes[id] = boxes[id] || { id: id, leaves: [], rank: 0, order: 0 };
      if (n.id() !== id) boxes[id].leaves.push(n);
    });
    const ids = Object.keys(boxes);
    ids.forEach(function (id) {
      if (!boxes[id].leaves.length) boxes[id].leaves.push(cy.getElementById(id));
      // the expand/collapse button always closes the stack
      boxes[id].leaves.sort(function (a, b) {
        return (a.hasClass('more-members') ? 1 : 0) - (b.hasClass('more-members') ? 1 : 0);
      });
    });

    const links = [];
    cy.edges().forEach(function (e) {
      const s = boxIdOf(e.source());
      const t = boxIdOf(e.target());
      if (s !== t) links.push([s, t]);
    });

    for (let pass = 0; pass < ids.length; pass++) {
      let changed = false;
      links.forEach(function (l) {
        if (boxes[l[1]].rank < boxes[l[0]].rank + 1 && boxes[l[0]].rank < ids.length) {
          boxes[l[1]].rank = boxes[l[0]].rank + 1;
          changed = true;
        }
      });
      if (!changed) break;
    }

    // "or instead of X" boxes are alternatives to a course, so they share that course's column
    ids.forEach(function (id) {
      if (!cy.getElementById(id).hasClass('alt')) return;
      const targetRanks = links.filter(function (l) { return l[0] === id; })
        .map(function (l) { return boxes[l[1]].rank; });
      if (targetRanks.length) boxes[id].rank = Math.max(Math.min.apply(null, targetRanks) - 1, 0);
    });

    const columns = {};
    ids.forEach(function (id) { (columns[boxes[id].rank] = columns[boxes[id].rank] || []).push(boxes[id]); });
    const ranks = Object.keys(columns).map(Number).sort(function (a, b) { return a - b; });
    ranks.forEach(function (r) {
      columns[r].sort(function (a, b) { return a.id < b.id ? -1 : 1; });
      columns[r].forEach(function (b, i) { b.order = i; });
    });

    // Reduce crossings: order each column by the average position of the boxes it is linked to
    for (let sweep = 0; sweep < 4; sweep++) {
      ranks.forEach(function (r) {
        columns[r].forEach(function (b) {
          const peers = links.filter(function (l) { return l[0] === b.id || l[1] === b.id; })
            .map(function (l) { return boxes[l[0] === b.id ? l[1] : l[0]]; })
            .filter(function (p) { return p.rank !== b.rank; });
          b.barycenter = peers.length
            ? peers.reduce(function (sum, p) { return sum + p.order; }, 0) / peers.length : b.order;
        });
        columns[r].sort(function (a, b) { return a.barycenter - b.barycenter; });
        columns[r].forEach(function (b, i) { b.order = i; });
      });
    }

    cy.batch(function () {
      ranks.forEach(function (r) {
        const col = columns[r];
        const isGroup = function (b) { return cy.getElementById(b.id).isParent(); };
        const heightOf = function (b) {
          return isGroup(b) ? b.leaves.length * ROW_HEIGHT + GROUP_LABEL_SPACE : ROW_HEIGHT;
        };
        const total = col.reduce(function (sum, b) { return sum + heightOf(b) + BOX_GAP; }, -BOX_GAP);
        let y = -total / 2;
        col.forEach(function (b) {
          const start = y + (isGroup(b) ? GROUP_LABEL_SPACE : 0);
          b.leaves.forEach(function (leaf, i) {
            leaf.position({ x: r * COLUMN_WIDTH, y: start + i * ROW_HEIGHT + ROW_HEIGHT / 2 });
          });
          y += heightOf(b) + BOX_GAP;
        });
      });
    });
    cy.fit(undefined, 20);
  }

  function renderLegend(legend) {
    legendEl.innerHTML = '';
    legend.forEach(function (item) {
      const entry = document.createElement('span');
      const swatch = document.createElement('span');
      swatch.style.cssText = 'display:inline-block;width:12px;height:12px;border-radius:2px;margin-right:4px;background:' + item.color;
      entry.appendChild(swatch);
      entry.appendChild(document.createTextNode(item.department + (item.name ? ' ' + item.name : '')));
      legendEl.appendChild(entry);
    });
  }

  function mergeElements(data) {
    const fresh = data.nodes.concat(data.edges).filter(function (el) { return cy.getElementById(el.data.id).empty(); });
    cy.add(fresh);
    Object.keys(data.updates || {}).forEach(function (id) {
      const node = cy.getElementById(id);
      if (!node.empty()) node.data(data.updates[id]);
    });
  }

  function expandGroup(moreNode) {
    const hidden = moreNode.data('hidden') || [];
    if (moreNode.data('expanded')) {
      hidden.forEach(function (h) { cy.getElementById(h.data.id).remove(); });
      moreNode.data({ expanded: false, label: '+' + hidden.length + ' more' });
    } else {
      cy.add(hidden);
      moreNode.data({ expanded: true, label: 'Show fewer' });
    }
    layout();
  }

  function initGraph() {
    cy = cytoscape({
      container: document.getElementById('requirement-graph-canvas'),
      elements: payload.nodes.concat(payload.edges),
      style: style,
      wheelSensitivity: 0.3,
    });
    renderLegend(payload.legend);
    layout();

    cy.on('tap', 'node', function (evt) {
      const node = evt.target;
      const d = node.data();
      if (node.hasClass('more-members')) {
        expandGroup(node);
      } else if (d.more > 0) {
        fetch(url + '?expand=' + encodeURIComponent(d.course) + '&offset=' + d.offset)
          .then(function (r) { return r.json(); })
          .then(function (data) { mergeElements(data); layout(); });
      } else if (d.course && d.course !== course) {
        window.location.href = '/course/' + d.course;
      }
    });
    cy.on('mouseover', 'node', function (evt) {
      const d = evt.target.data();
      if (d.name) cy.container().title = d.course ? d.course + ' ' + d.name : d.name;
    });
    cy.on('mouseout', 'node', function () { cy.container().title = ''; });
  }

  toggle.addEventListener('click', function () {
    const open = body.style.display === 'none';
    body.style.display = open ? 'block' : 'none';
    toggle.textContent = open ? 'Hide graph' : 'Show graph';
    if (open) {
      if (!cy) initGraph(); else { cy.resize(); layout(); }
    }
  });

  fetch(url)
    .then(function (r) { return r.ok ? r.json() : null; })
    .then(function (data) {
      if (!data || data.empty || typeof cytoscape === 'undefined') return; // nothing to draw: card stays hidden
      payload = data;
      card.style.display = 'block';
    })
    .catch(function () {});
})();
