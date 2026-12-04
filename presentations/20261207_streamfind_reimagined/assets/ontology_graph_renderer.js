(function () {
  var rendered = false;

  function renderOntologyGraph() {
    var slide = document.getElementById('ontology-network-slide');
    if (rendered || !slide || Reveal.getCurrentSlide() !== slide || !window.d3 || !window.streamfindOntologyGraph) return;

    var wrap = slide.querySelector('.ontology-network-wrap');
    var svgElement = document.getElementById('ontology-network-svg');
    if (!wrap || !svgElement || !wrap.clientWidth || !wrap.clientHeight) return;

    var data = window.streamfindOntologyGraph;
    var count = document.getElementById('ontology-graph-count');
    if (count) {
      count.textContent = data.nodes.length.toLocaleString('en-US') + ' entities · ' +
        data.links.length.toLocaleString('en-US') + ' relationships';
    }
    var groups = {};
    data.nodes.forEach(function (node) { groups[node.group] = (groups[node.group] || 0) + 1; });
    slide.querySelectorAll('[data-ontology-group]').forEach(function (entry) {
      var groupCount = entry.querySelector('strong');
      if (groupCount) groupCount.textContent = (groups[entry.getAttribute('data-ontology-group')] || 0).toLocaleString('en-US');
    });
    var classes = {};
    data.nodes.forEach(function (node) { classes[node.class] = (classes[node.class] || 0) + 1; });
    slide.querySelectorAll('[data-ontology-class]').forEach(function (entry) {
      var classCount = entry.querySelector('strong');
      if (classCount) classCount.textContent = (classes[entry.getAttribute('data-ontology-class')] || 0).toLocaleString('en-US');
    });

    var width = wrap.clientWidth;
    var height = wrap.clientHeight;
    var svg = d3.select(svgElement).attr('viewBox', '0 0 ' + width + ' ' + height);
    var layer = svg.append('g');
    var zoom = d3.zoom().scaleExtent([.08, 4]).on('zoom', function (event) {
      layer.attr('transform', event.transform);
    });
    svg.call(zoom);

    var links = data.links.map(function (link) { return Object.assign({}, link); });
    var nodes = data.nodes.map(function (node) { return Object.assign({}, node); });
    var nodeById = new Map(nodes.map(function (node) { return [node.id, node]; }));
    links.forEach(function (link) {
      link.source = nodeById.get(link.source);
      link.target = nodeById.get(link.target);
    });
    var colors = {
      core: '#718394',
      mass_spec: '#2f79a8',
      raman: '#8a62ad',
      sensors: '#3d8b68',
      statistics: '#c58b2c',
      api_command: '#c23b55'
    };

    var link = layer.append('g')
      .attr('stroke', '#9db7c8')
      .attr('stroke-opacity', .3)
      .selectAll('line')
      .data(links)
      .join('line')
      .attr('x1', function (d) { return d.source.x; })
      .attr('y1', function (d) { return d.source.y; })
      .attr('x2', function (d) { return d.target.x; })
      .attr('y2', function (d) { return d.target.y; });
    var node = layer.append('g')
      .selectAll('circle')
      .data(nodes)
      .join('circle')
      .attr('r', function (d) { return Math.min(7, 2.2 + Math.sqrt(d.degree)); })
      .attr('cx', function (d) { return d.x; })
      .attr('cy', function (d) { return d.y; })
      .attr('fill', function (d) { return d.class === 'ApiCommand' ? colors.api_command : (colors[d.group] || colors.core); })
      .attr('fill-opacity', .85)
      .style('cursor', 'grab');

    node.append('title').text(function (d) { return d.prefLabel || d.label; });
    var tooltip = document.createElement('div');
    tooltip.className = 'ontology-graph-tooltip';
    tooltip.style.display = 'none';
    wrap.appendChild(tooltip);

    function escapeHtml(value) {
      return String(value).replace(/[&<>"']/g, function (character) {
        return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[character];
      });
    }
    function endpointId(endpoint) { return typeof endpoint === 'object' ? endpoint.id : endpoint; }
    function nodeRadius(d) { return Math.min(7, 2.2 + Math.sqrt(d.degree)); }
    var activeSearchQuery = '';
    var hoveredNode = null;
    function matchesSearch(d) {
      var searchableText = [d.label, d.prefLabel, d.definition].map(function (value) {
        return String(value || '').toLowerCase();
      }).join(' ');
      return !activeSearchQuery || searchableText.includes(activeSearchQuery);
    }
    function applySearchHighlight() {
      node.attr('fill-opacity', function (d) { return matchesSearch(d) ? 1 : .12; });
    }
    function groupLabel(group) {
      return {
        core: 'Core',
        mass_spec: 'Mass spectrometry',
        raman: 'Raman',
        sensors: 'Sensors',
        statistics: 'Statistics'
      }[group] || group;
    }
    function highlightConnections(selected) {
      if (activeSearchQuery) return;
      link.attr('stroke', function (d) {
        return endpointId(d.source) === selected.id || endpointId(d.target) === selected.id ? '#f0b44d' : '#9db7c8';
      }).attr('stroke-opacity', function (d) {
        return endpointId(d.source) === selected.id || endpointId(d.target) === selected.id ? .95 : .08;
      }).attr('stroke-width', function (d) {
        return endpointId(d.source) === selected.id || endpointId(d.target) === selected.id ? 2.5 : 1;
      });
      node.attr('fill-opacity', function (d) {
        return d.id === selected.id || links.some(function (edge) {
          return (endpointId(edge.source) === selected.id && endpointId(edge.target) === d.id) ||
            (endpointId(edge.target) === selected.id && endpointId(edge.source) === d.id);
        }) ? 1 : .12;
      }).attr('r', function (d) { return d.id === selected.id ? nodeRadius(d) + 3 : nodeRadius(d); })
        .attr('stroke', function (d) { return d.id === selected.id ? '#fff3c4' : 'none'; })
        .attr('stroke-width', function (d) { return d.id === selected.id ? 3 : 0; });
    }
    function clearHighlight() {
      link.attr('stroke', '#9db7c8').attr('stroke-opacity', .3).attr('stroke-width', 1);
      node.attr('fill-opacity', .85).attr('r', nodeRadius).attr('stroke', 'none').attr('stroke-width', 0);
      applySearchHighlight();
    }
    node.on('mouseenter', function (event, d) {
      hoveredNode = d;
      highlightConnections(d);
      tooltip.innerHTML = '<strong>' + escapeHtml(d.prefLabel || d.label) + '</strong>' +
        '<span class="ontology-graph-tooltip-id">' + escapeHtml(d.label + ' · ' + (d.class || 'Entity')) + '</span>' +
        (d.definition ? '<span class="ontology-graph-tooltip-definition">' + escapeHtml(d.definition) + '</span>' : '') +
        '<span>' + escapeHtml(groupLabel(d.group)) + ' · ' + d.degree + ' relationships</span>';
      tooltip.style.display = 'block';
      tooltip.style.left = (event.offsetX + 12) + 'px';
      tooltip.style.top = (event.offsetY + 12) + 'px';
    }).on('mousemove', function (event) {
      tooltip.style.left = (event.offsetX + 12) + 'px';
      tooltip.style.top = (event.offsetY + 12) + 'px';
    }).on('mouseleave', function () {
      hoveredNode = null;
      tooltip.style.display = 'none';
      clearHighlight();
    });

    var simulation = d3.forceSimulation(nodes)
      .force('link', d3.forceLink(links).id(function (d) { return d.id; }).distance(36))
      .force('charge', d3.forceManyBody().strength(-32))
      .force('center', d3.forceCenter(width / 2, height / 2))
      .on('tick', function () {
        link.attr('x1', function (d) { return d.source.x; })
          .attr('y1', function (d) { return d.source.y; })
          .attr('x2', function (d) { return d.target.x; })
          .attr('y2', function (d) { return d.target.y; });
        node.attr('cx', function (d) { return d.x; }).attr('cy', function (d) { return d.y; });
      });
    node.call(d3.drag()
      .on('start', function (event, d) { if (!event.active) simulation.alphaTarget(.25).restart(); d.fx = d.x; d.fy = d.y; })
      .on('drag', function (event, d) { d.fx = event.x; d.fy = event.y; })
      .on('end', function (event, d) { if (!event.active) simulation.alphaTarget(0); d.fx = null; d.fy = null; }));

    var search = document.getElementById('ontology-graph-search');
    if (search) search.addEventListener('input', function () {
      activeSearchQuery = search.value.trim().toLowerCase();
      clearHighlight();
      if (!activeSearchQuery && hoveredNode) highlightConnections(hoveredNode);
    });
    rendered = true;
  }

  Reveal.on('ready', renderOntologyGraph);
  Reveal.on('slidechanged', renderOntologyGraph);
})();
