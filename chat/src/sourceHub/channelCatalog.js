/**
 * Fixed Source Hub channels — not runtime-imported plugins.
 * To add a module: add backend package + Vue view + one entry here + route.
 */
export const SOURCE_CHANNELS = [
  {
    id: 'topic_news',
    name: '专题新闻',
    icon: '新',
    routeName: 'source-hub-topic-news',
    path: '/source-hub/topic-news'
  },
  {
    id: 'github',
    name: 'GitHub',
    icon: 'G',
    routeName: 'source-hub-github',
    path: '/source-hub/github'
  },
  {
    id: 'bilibili',
    name: 'B站',
    icon: 'B',
    routeName: 'source-hub-bilibili',
    path: '/source-hub/bilibili'
  },
  {
    id: 'skills',
    name: 'Skills',
    icon: 'S',
    routeName: 'source-hub-skills',
    path: '/source-hub/skills'
  }
]

export function getChannel(id) {
  return SOURCE_CHANNELS.find((c) => c.id === id) || null
}

export function channelPath(id) {
  return getChannel(id)?.path || '/source-hub'
}
