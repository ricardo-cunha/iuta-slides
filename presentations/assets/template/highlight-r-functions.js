(function (root) {
  var hljs = root.hljs;
  if (!hljs || !hljs.getLanguage('r')) return;

  var baseR = hljs.getLanguage('r');
  var functionCall = {
    scope: 'title.function_',
    begin: /\b(?!function\b|if\b|for\b|while\b|switch\b|repeat\b|else\b|return\b|next\b|break\b)[A-Za-z.][A-Za-z0-9._]*(?=\s*\()/,
    relevance: 0
  };

  hljs.registerLanguage('r', function () {
    return Object.assign({}, baseR, {
      contains: [functionCall].concat(baseR.contains || [])
    });
  });
})(window);
