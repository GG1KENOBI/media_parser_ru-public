/*
 * Считает раскладки карты оригинальным алгоритмом TG Atlas (web/static/tg/layout.js).
 *
 * Результат: web/data/tg_original_layout.json
 *   topics  — органические архипелаги по группам тем
 *   regions — регионы, размещённые на силуэте России
 *
 * Использование:
 *   node scripts/build_tg_original_layout.js
 */

const fs = require('fs');
const path = require('path');

const root = path.resolve(__dirname, '..');

global.window = {};
global.localStorage = {
  getItem: () => null,
  setItem: () => {},
};

require(path.join(root, 'web/static/tg/taxonomy.js'));
require(path.join(root, 'web/static/tg/topics.js'));
require(path.join(root, 'web/static/tg/layout.js'));

const dataPath = path.join(root, 'web/static/tg/data/channels.json');
const outPath = path.join(root, 'web/data/tg_original_layout.json');

const payload = JSON.parse(fs.readFileSync(dataPath, 'utf8'));
if (!Array.isArray(payload.channels) || !payload.channels.length) {
  throw new Error('Нет каналов в web/static/tg/data/channels.json');
}

const enriched = payload.channels.map((channel) => window.Topics.enrich(channel));

const topics = window.Layout.buildClusterLayout(enriched, 'topic');
const regions = window.Layout.buildClusterLayout(enriched, 'region');

function round(value, digits = 2) {
  return Number(Number(value).toFixed(digits));
}

function slimNode(node) {
  const topic = window.Topics.byId[node.subcategory] || window.Topics.byId.other;
  const group = window.Topics.groupsById[node.topic_group] || {};
  return {
    username: node.username,
    name: node.name || node.username,
    subscribers: node.subscribers || 0,
    topic: node.subcategory,
    topic_label: topic.label,
    topic_group: node.topic_group,
    topic_group_label: group.label || '',
    region: node.region || '',
    channel_type: node.channel_type || '',
    x: round(node.x),
    y: round(node.y),
    radius: round(node.radius),
    cluster: node.cluster,
    neighbourhood: node.neighbourhood,
    color: node.color,
  };
}

function slimLayout(layout) {
  return {
    mode: layout.mode,
    width: round(layout.width),
    height: round(layout.height),
    nodes: layout.nodes.map(slimNode),
    clusters: layout.clusters.map((cluster) => ({
      id: cluster.id,
      label: cluster.label,
      color: cluster.color,
      count: cluster.count,
      x: round(cluster.x),
      y: round(cluster.y),
      width: round(cluster.width),
      height: round(cluster.height),
      cx: round(cluster.cx),
      cy: round(cluster.cy),
      labelY: round(cluster.labelY),
    })),
    clouds: layout.clouds.map((cloud) => ({
      id: cloud.id,
      cluster: cloud.cluster,
      label: cloud.label,
      color: cloud.color,
      count: cloud.count,
      x: round(cloud.x),
      y: round(cloud.y),
      radius: round(cloud.radius),
      labelY: round(cloud.labelY),
      outline: cloud.outline.map((point) => ({
        x: round(point.x),
        y: round(point.y),
      })),
    })),
  };
}

const result = {
  generated_at: new Date().toISOString(),
  taxonomy_version: window.Topics.taxonomy.version,
  topics: slimLayout(topics),
  regions: slimLayout(regions),
};

fs.mkdirSync(path.dirname(outPath), { recursive: true });
fs.writeFileSync(outPath, JSON.stringify(result), 'utf8');

console.log('каналов:', enriched.length);
console.log(
  'topics:',
  topics.nodes.length,
  'точек,',
  topics.clusters.length,
  'кластеров,',
  topics.clouds.length,
  'облаков',
);
console.log(
  'regions:',
  regions.nodes.length,
  'точек,',
  regions.clusters.length,
  'регионов,',
  regions.clouds.length,
  'облаков',
);
console.log('сохранено:', outPath, `(${(fs.statSync(outPath).size / 1024).toFixed(0)} КБ)`);
