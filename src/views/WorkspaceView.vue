<template>
  <div class="workspace-shell">
    <header class="topbar">
      <div class="brand">
        <div class="logo">W</div>
        <div>
          <PageBackLink />
          <p class="workspace-id">文件仓库编号：{{ workspaceId }}</p>
          <p class="workspace-hint">收件文件确认后归档到资料库；保留原文件，可随时移动、重命名或删除</p>
        </div>
      </div>

      <div class="top-actions">
        <input
          v-model="searchKeyword"
          class="search-input"
          type="text"
          placeholder="搜索文件或命令..."
          @keyup.enter="loadFiles"
        />
        <button type="button" class="icon-btn" :disabled="isBusy" @click="refreshAll">刷新</button>
      </div>
    </header>

    <section class="workspace-grid">
      <aside class="pipeline">
        <div class="lane-head">
          <h2>文件范围</h2>
        </div>

        <div class="pipeline-summary">
          <div class="summary-card">
            <strong>{{ fileScope === 'skills' ? skillLibraryItems.length : visibleFileItems.length }}</strong>
            <span>{{ fileScope === 'skills' ? '技能包' : '当前文件' }}</span>
          </div>
          <div class="summary-card">
            <strong>{{ directoryOptions.length }}</strong>
            <span>可浏览目录</span>
          </div>
        </div>

        <div class="scope-card-list">
          <article
            class="lane-card"
            :class="{ selected: fileScope === 'all' }"
            @click="applyFileScope('all')"
          >
            <div class="lane-title">全部资料</div>
            <div class="lane-meta">浏览文件仓库内所有可见文件。</div>
          </article>
          <article
            class="lane-card"
            :class="{ selected: fileScope === 'library' }"
            @click="applyFileScope('library')"
          >
            <div class="lane-title">正式资料</div>
            <div class="lane-meta">已归档到 library 的正式文件。</div>
          </article>
          <article
            class="lane-card"
            :class="{ selected: fileScope === 'notes' }"
            @click="applyFileScope('notes')"
          >
            <div class="lane-title">人工笔记</div>
            <div class="lane-meta">FloatMD / Markdown 笔记，可检索并加入主管知识库。</div>
          </article>
          <article
            class="lane-card"
            :class="{ selected: fileScope === 'weekly_reports' }"
            @click="applyFileScope('weekly_reports')"
          >
            <div class="lane-title">知识周报</div>
            <div class="lane-meta">信源周报与周期报告，按周存放。</div>
          </article>
          <article
            class="lane-card"
            :class="{ selected: fileScope === 'skills' }"
            @click="applyFileScope('skills')"
          >
            <div class="lane-title">技能库</div>
            <div class="lane-meta">可导入到会话工作区的 Skill 包；导入后复制一份到 .chaco/skills。</div>
          </article>
          <article
            class="lane-card"
            :class="{ selected: fileScope === 'exchange' }"
            @click="applyFileScope('exchange')"
          >
            <div class="lane-title">交换区</div>
            <div class="lane-meta">各设备交付/交换的文件；确认有用后放入正式资料库。</div>
          </article>
          <article
            class="lane-card"
            :class="{ selected: fileScope === 'worker_uploads' }"
            @click="applyFileScope('worker_uploads')"
          >
            <div class="lane-title">Worker 收件</div>
            <div class="lane-meta">各设备/Worker 上传到主系统的文件，确认后归档或清理。</div>
          </article>
          <article
            class="lane-card"
            :class="{ selected: fileScope === 'mobile_uploads' }"
            @click="applyFileScope('mobile_uploads')"
          >
            <div class="lane-title">手机上传</div>
            <div class="lane-meta">手机 App“提交仓库审核”暂存的文件。</div>
          </article>
        </div>

        <footer class="lane-footer">
          <span class="status-dot"></span>
          <span>系统运行正常</span>
        </footer>
      </aside>

      <main class="files-area">
        <div class="files-head">
          <div class="files-heading">
            <div class="files-title">仓库文件</div>
            <div v-if="fileScope !== 'skills'" class="view-switch" aria-label="文件视图">
              <button
                type="button"
                :class="{ active: fileViewMode === 'category' }"
                @click="fileViewMode = 'category'"
              >分类视图</button>
              <button
                type="button"
                :class="{ active: fileViewMode === 'directory' }"
                @click="fileViewMode = 'directory'"
              >目录视图</button>
            </div>
          </div>

          <div v-if="fileScope === 'skills'" class="toolbar">
            <button type="button" class="toolbar-btn" :disabled="loading.files" @click="loadFiles">刷新技能库</button>
          </div>
          <div v-else class="toolbar">
            <select v-model="retentionFilter" class="retention-filter" title="按长期保留状态筛选">
              <option value="all">全部文件</option>
              <option value="retained">长期保留</option>
              <option value="normal">普通文件</option>
            </select>
            <button type="button" class="toolbar-btn compact-upload" :disabled="isBusy" @click="chooseUploadFiles">
              导入文件
            </button>
            <button type="button" class="toolbar-btn" :disabled="isBusy" @click="triggerOrganize" title="补摘要、清失效路径；不会按扩展名搬文件夹">
              重新分析
            </button>
            <button type="button" class="toolbar-btn cleanup-button" :disabled="isBusy" @click="openCleanupWindow">
              快捷清理
            </button>
            <input
              ref="uploadInputRef"
              class="hidden-file-input"
              type="file"
              multiple
              @change="handleUploadFiles"
            />
          </div>
        </div>

        <div v-if="fileScope === 'skills'" class="skill-library-panel">
          <div class="skill-library-head">
            <div>
              <strong>技能库</strong>
              <span>只展示 Skill 文件夹，不做文件分析；导入时整包复制。</span>
            </div>
            <span class="count-pill">{{ skillLibraryItems.length }}</span>
          </div>
          <div v-if="skillLibraryLoading" class="category-empty">正在读取技能库…</div>
          <div v-else-if="!skillLibraryItems.length" class="category-empty">
            <strong>技能库为空</strong>
            <span>把 Skill 文件夹放到 data/chaco/skills/ 即可。</span>
          </div>
          <div v-else class="skill-library-grid">
            <article
              v-for="skill in skillLibraryItems"
              :key="skill.source_path"
              class="skill-library-card"
            >
              <div class="skill-library-icon">SK</div>
              <strong class="skill-library-name">{{ skill.display_name || skill.name }}</strong>
              <p class="skill-library-desc">{{ skill.description || '未提供说明' }}</p>
              <span class="skill-library-path">{{ skill.source_path }}</span>
            </article>
          </div>
        </div>
        <template v-else>
        <div v-if="fileViewMode === 'directory'" class="target-row">
          <label>浏览目录</label>
          <select :value="selectedBrowseDir" :disabled="!canBrowseDirectory" @change="handleBrowseDirChange($event.target.value)">
            <option v-for="dir in directoryOptions" :key="`browse-${dir}`" :value="dir">{{ dir }}</option>
          </select>
          <span class="target-hint">
            {{ canBrowseDirectory ? '按目录切换浏览，文件列表仅显示当前目录下的内容。' : '当前正在使用快速筛选，如需按目录浏览请先切回“全部”。' }}
          </span>
        </div>

        <div v-if="fileViewMode === 'directory'" class="table-wrap">
          <table class="file-table">
            <thead>
              <tr>
                <th class="col-selector"></th>
                <th>文件名</th>
                <th>类型</th>
                <th>内容分类</th>
                <th>来源</th>
                <th>分析</th>
                <th>知识库</th>
                <th>保留</th>
                <th>修改时间</th>
              </tr>
            </thead>
            <tbody>
              <tr
                v-for="file in visibleFileItems"
                :key="file.path"
                :class="{ selected: selectedFilePath === file.path }"
                @click="selectedFilePath = file.path"
                @dblclick="openWorkspaceItem(file)"
              >
                <td class="col-selector">
                  <input
                    v-if="fileScope === 'pending_review'"
                    v-model="reviewSelectedPaths"
                    type="checkbox"
                    :value="file.path"
                    aria-label="选择待审核文件"
                    @click.stop
                  />
                  <span v-else class="selector" :class="{ active: selectedFilePath === file.path }"></span>
                </td>
                <td>
                  <div class="name-cell">
                    <strong>{{ file.name }}</strong>
                    <span>{{ file.delivery_id ? (file.task_title || '未命名任务') : file.path }}</span>
                  </div>
                </td>
                <td>
                  <span class="type-badge" :class="fileTypeClass(file.name)">
                    {{ fileType(file.name) }}
                  </span>
                </td>
                <td>
                  <span class="category-pill">{{ file.semantic_category_label || '待分类' }}</span>
                </td>
                <td>
                  <span v-if="file.source_label" class="source-pill" :title="file.worker_id">{{ file.source_label }}</span>
                  <span v-else class="source-muted">—</span>
                </td>
                <td>
                  <span
                    class="index-light"
                    :class="fileIndexState(file).className"
                    :title="fileIndexState(file).label"
                    :aria-label="fileIndexState(file).label"
                  ></span>
                </td>
                <td>
                  <button
                    v-if="canToggleFileKnowledge(file)"
                    type="button"
                    class="knowledge-mark"
                    :class="{ active: file.knowledge_enabled }"
                    :disabled="isBusy"
                    :title="file.knowledge_enabled ? '已加入主管知识库，点击移出' : '未加入主管知识库，点击加入'"
                    @click.stop="toggleFileKnowledge(file)"
                  >{{ file.knowledge_enabled ? '已加入' : '未加入' }}</button>
                  <span v-else class="source-muted">—</span>
                </td>
                <td>
                  <button
                    type="button"
                    class="retain-mark"
                    :class="{ active: file.retained }"
                    :title="file.retained ? '取消长期保留' : '设为长期保留'"
                    @click.stop="toggleFileRetention(file)"
                  >{{ file.retained ? '◆' : '◇' }}</button>
                </td>
                <td>{{ formatRelative(file.modified_at) }}</td>
              </tr>
              <tr v-if="visibleFileItems.length === 0">
                <td colspan="9" class="empty-row">当前筛选下没有可管理文件</td>
              </tr>
            </tbody>
          </table>
        </div>

        <div v-else class="category-view">
          <div v-if="categorySections.length" class="category-slider">
            <button type="button" class="category-slider-arrow" aria-label="向左查看更多分类" @click="scrollCategoryStrip(-1)">‹</button>
            <div ref="categoryStripRef" class="category-overview" @wheel="handleCategoryWheel">
              <button
                v-for="section in categorySections"
                :key="`overview-${section.id}`"
                type="button"
                class="category-overview-card"
                :class="[`accent-${section.accent || 'muted'}`, { active: activeCategorySection?.id === section.id }]"
                @click="focusCategory(section.id, $event)"
              >
                <span class="category-symbol">{{ section.symbol || '类' }}</span>
                <span class="category-overview-copy">
                  <strong>{{ section.label }}</strong>
                  <small>{{ section.description }}</small>
                  <em class="category-recent">最近更新 {{ formatRelative(section.latest_modified_at) }}</em>
                </span>
                <b>{{ section.files.length }}</b>
              </button>
            </div>
            <button type="button" class="category-slider-arrow" aria-label="向右查看更多分类" @click="scrollCategoryStrip(1)">›</button>
          </div>

          <div v-if="activeCategorySection" class="category-groups">
              <div class="category-file-grid">
                <article
                  v-for="file in activeCategorySection.files"
                  :key="file.path"
                  class="category-file-card"
                  :class="{ selected: selectedFilePath === file.path }"
                  @click="selectedFilePath = file.path"
                  @dblclick="openWorkspaceItem(file)"
                >
                  <div class="category-file-topline">
                    <input
                      v-if="fileScope === 'pending_review'"
                      v-model="reviewSelectedPaths"
                      class="review-card-checkbox"
                      type="checkbox"
                      :value="file.path"
                      aria-label="选择待审核文件"
                      @click.stop
                    />
                    <span class="type-badge" :class="fileTypeClass(file.name)">{{ fileType(file.name) }}</span>
                    <span
                      class="index-light"
                      :class="fileIndexState(file).className"
                      :title="fileIndexState(file).label"
                      :aria-label="fileIndexState(file).label"
                    ></span>
                    <button
                      v-if="canToggleFileKnowledge(file)"
                      type="button"
                      class="knowledge-mark compact"
                      :class="{ active: file.knowledge_enabled }"
                      :disabled="isBusy"
                      :title="file.knowledge_enabled ? '已加入主管知识库，点击移出' : '未加入主管知识库，点击加入'"
                      @click.stop="toggleFileKnowledge(file)"
                    >{{ file.knowledge_enabled ? '知识库' : '未加入' }}</button>
                    <button
                      type="button"
                      class="retain-mark"
                      :class="{ active: file.retained }"
                      :title="file.retained ? '取消长期保留' : '设为长期保留'"
                      @click.stop="toggleFileRetention(file)"
                    >{{ file.retained ? '◆' : '◇' }}</button>
                    <span class="category-file-time">{{ formatRelative(file.modified_at) }}</span>
                  </div>
                  <strong class="category-file-name" :title="file.name">{{ file.name }}</strong>
                  <p>{{ file.display_summary || '暂时没有可显示的内容摘要。' }}</p>
                  <div v-if="file.tags?.length" class="category-file-tags">
                    <span v-for="tag in file.tags.slice(0, 4)" :key="`${file.path}-${tag}`">{{ tag }}</span>
                  </div>
                  <div class="category-file-footer">
                    <span :title="file.path">{{ file.delivery_id ? (file.task_title || '未命名任务') : (file.dir === '.' ? '仓库根目录' : file.dir) }}</span>
                    <span v-if="file.source_label">{{ file.source_label }}</span>
                  </div>
                </article>
              </div>
          </div>
          <div v-else class="category-empty">
            <strong>当前范围没有文件</strong>
            <span>可导入文件，或切换左侧文件范围。</span>
          </div>
        </div>
        </template>
      </main>

      <div v-if="cleanupModalVisible" class="workspace-modal-backdrop cleanup-backdrop" @click.self="closeCleanupWindow">
        <div class="workspace-modal cleanup-modal">
          <header class="workspace-modal-head">
            <div>
              <h3>快捷清理</h3>
              <p>按未使用时长、使用次数、重复内容、存放时间和体积排序；长期保留文件不会进入候选。</p>
            </div>
            <button type="button" class="row-btn" @click="closeCleanupWindow">关闭</button>
          </header>
          <div class="cleanup-summary">
            <span>候选 {{ cleanupCandidates.length }}</span>
            <span>已选 {{ cleanupSelectedPaths.length }}</span>
            <span>长期保留 {{ cleanupRetained.length }}</span>
            <button type="button" class="row-btn" @click="toggleAllCleanupCandidates">
              {{ cleanupAllSelected ? '取消全选' : '全选候选' }}
            </button>
          </div>
          <div class="cleanup-list">
            <label v-for="file in cleanupCandidates" :key="`cleanup-${file.path}`" class="cleanup-item">
              <input v-model="cleanupSelectedPaths" type="checkbox" :value="file.path" />
              <span class="cleanup-rank">{{ file.cleanup_score }}</span>
              <span class="cleanup-copy">
                <strong>{{ file.name }}</strong>
                <small>{{ file.path }}</small>
                <em>{{ (file.cleanup_reasons || []).join(' · ') }}</em>
              </span>
              <span class="cleanup-meta">{{ formatSize(file.size) }}<br />打开 {{ file.usage_count || 0 }} 次</span>
            </label>
            <p v-if="!cleanupLoading && cleanupCandidates.length === 0" class="empty-row">没有可清理的普通文件</p>
            <p v-if="cleanupLoading" class="empty-row">正在分析仓库…</p>
          </div>
          <section class="trash-section">
            <div class="trash-section-head">
              <strong>回收站（{{ trashItems.length }}）</strong>
              <button type="button" class="row-btn" :disabled="cleanupLoading" @click="purgeExpiredTrashItems">清除已到期</button>
            </div>
            <div v-if="trashItems.length" class="trash-list">
              <div v-for="item in trashItems.slice(0, 20)" :key="item.trash_id" class="trash-item">
                <span><strong>{{ item.name }}</strong><small>{{ item.original_path }} · 保留至 {{ formatDate(item.purge_after) }}</small></span>
                <button type="button" class="row-btn" :disabled="cleanupLoading || !item.exists" @click="restoreTrashItem(item)">恢复</button>
              </div>
            </div>
            <p v-else class="trash-empty">回收站为空</p>
          </section>
          <footer class="workspace-modal-actions">
            <span>已选文件会先移入可恢复的回收站，并同步移除文件分析与主管知识库索引。</span>
            <button type="button" class="row-btn danger" :disabled="cleanupLoading || cleanupSelectedPaths.length === 0" @click="confirmCleanupBatch">
              移入回收站 {{ cleanupSelectedPaths.length ? `(${cleanupSelectedPaths.length})` : '' }}
            </button>
          </footer>
        </div>
      </div>

      <div v-if="moveModalVisible" class="workspace-modal-backdrop" @click.self="closeMovePicker">
        <div class="workspace-modal">
          <header class="workspace-modal-head">
            <h3>移动文件</h3>
            <button type="button" class="row-btn" @click="closeMovePicker">关闭</button>
          </header>
          <p class="workspace-modal-meta">
            {{ moveSourceFile?.name || '' }}
            <span>{{ moveSourceFile?.path || '' }}</span>
          </p>
          <label class="workspace-modal-label">目标文件夹（data/chaco 内）</label>
          <input
            v-model.trim="moveDirFilter"
            class="workspace-modal-search"
            type="text"
            placeholder="筛选目录..."
          />
          <div class="workspace-modal-dirs">
            <button
              v-for="dir in filteredMoveDirectories"
              :key="`move-dir-${dir}`"
              type="button"
              class="workspace-dir-item"
              :class="{ active: moveTargetDir === dir }"
              @click="moveTargetDir = dir"
            >
              {{ dir }}
            </button>
            <div v-if="filteredMoveDirectories.length === 0" class="empty-row">没有匹配的目录</div>
          </div>
          <footer class="workspace-modal-actions">
            <button type="button" class="row-btn" :disabled="isBusy" @click="closeMovePicker">取消</button>
            <button type="button" class="row-btn primary" :disabled="isBusy || !moveSourceFile" @click="confirmMovePicker">
              {{ isBusy ? '移动中...' : '确认移动' }}
            </button>
          </footer>
        </div>
      </div>

      <aside class="console">
        <header class="console-head">
          <h2>文件详情</h2>
        </header>

        <section class="console-block">
          <h3>当前上下文</h3>
          <div class="context-list">
            <div class="context-item">仓库根目录：{{ shortPath(context.workspace_root) || '-' }}</div>
            <div class="context-item">暂存根目录：{{ shortPath(context.current_work_dir) || '-' }}</div>
            <div class="context-item">当前筛选：{{ currentScopeLabel }}</div>
          </div>
        </section>

        <section class="console-block">
          <h3>{{ selectedWorkspaceFile ? '选中文件' : '操作引导' }}</h3>
          <template v-if="selectedWorkspaceFile">
            <div class="detail-grid">
              <div v-for="item in selectedFileMetaRows" :key="item.label" class="detail-item">
                <span class="detail-label">{{ item.label }}</span>
                <strong>{{ item.value }}</strong>
              </div>
            </div>
            <label class="category-editor">
              <span>调整内容分类</span>
              <select
                :value="selectedWorkspaceFile.semantic_category || 'uncategorized'"
                :disabled="isBusy"
                @change="updateSelectedFileCategory($event.target.value)"
              >
                <option v-for="category in semanticCategories" :key="category.id" :value="category.id">
                  {{ category.label }}
                </option>
              </select>
            </label>
            <div v-if="selectedWorkspaceFile.display_summary" class="file-summary-card">
              <span>内容摘要</span>
              <p>{{ selectedWorkspaceFile.display_summary }}</p>
              <div v-if="selectedWorkspaceFile.tags?.length" class="category-file-tags">
                <span v-for="tag in selectedWorkspaceFile.tags" :key="`detail-${tag}`">{{ tag }}</span>
              </div>
            </div>
            <div class="recommend-card">
              <span class="recommend-badge">{{ selectedFileStageLabel }}</span>
              <p>{{ selectedFileRecommendation }}</p>
            </div>
            <div class="detail-actions">
              <button type="button" class="row-btn" :disabled="isBusy" @click="openSelectedFile">打开</button>
              <button type="button" class="row-btn" :disabled="isBusy" @click="revealSelectedFile">打开位置</button>
              <button type="button" class="row-btn" :disabled="isBusy" @click="copySelectedFilePath">复制路径</button>
              <button
                type="button"
                class="row-btn retain-action"
                :class="{ active: selectedWorkspaceFile.retained }"
                :disabled="isBusy"
                @click="toggleFileRetention(selectedWorkspaceFile)"
              >{{ selectedWorkspaceFile.retained ? '取消长期保留' : '长期保留' }}</button>
              <button
                v-if="canToggleSelectedKnowledge"
                type="button"
                class="row-btn"
                :class="{ active: selectedWorkspaceFile.knowledge_enabled }"
                :disabled="isBusy"
                @click="toggleFileKnowledge(selectedWorkspaceFile)"
              >{{ selectedWorkspaceFile.knowledge_enabled ? '移出主管知识库' : '加入主管知识库' }}</button>
              <button
                v-if="isCurrentWorkFile"
                type="button"
                class="row-btn primary"
                :disabled="isBusy"
                :title="String(selectedWorkspaceFile?.path || '').startsWith('temp/exchange/') ? '交换区确认后放入正式资料 library/' : '将原文件移动到正式资料 library/'"
                @click="archiveSelectedFile"
              >
                {{ String(selectedWorkspaceFile?.path || '').startsWith('temp/exchange/') ? '放入正式资料' : '归档到资料库' }}
              </button>
              <button type="button" class="row-btn" :disabled="isBusy" @click="openMovePicker(selectedWorkspaceFile)">移动到…</button>
              <button type="button" class="row-btn" :disabled="isBusy" @click="renameWorkspaceItem(selectedWorkspaceFile)">重命名</button>
              <button
                type="button"
                class="row-btn danger"
                :disabled="isBusy || selectedWorkspaceFile.retained"
                :title="selectedWorkspaceFile.retained ? '请先取消长期保留' : '删除文件'"
                @click="deleteWorkspaceItem(selectedWorkspaceFile)"
              >删除</button>
            </div>
          </template>
          <p v-else class="empty-note">在中间列表选中文件后，这里会显示处理建议。</p>
        </section>

      </aside>
    </section>
  </div>
</template>

<script setup>
import PageBackLink from '@/components/PageBackLink.vue'
import { computed, h, onMounted, reactive, ref } from 'vue'
import { useRoute } from 'vue-router'
import { Modal, message } from 'ant-design-vue'
import {
  archiveWorkspaceFiles,
  promoteExchangeFile,
  deleteWorkspaceCleanupBatch,
  deleteWorkspaceFile,
  getWorkspaceCleanupCandidates,
  getWorkspaceContext,
  getWorkspaceCategories,
  getWorkspaceDirectories,
  getWorkspaceFiles,
  listWorkspaceSkillCatalog,
  getWorkspaceTrash,
  moveWorkspaceFile,
  openWorkspaceFile,
  organizeWorkspaceFiles,
  renameWorkspaceFile,
  rejectWorkspaceFiles,
  revealWorkspaceFile,
  restoreWorkspaceTrash,
  purgeWorkspaceTrash,
  setWorkspaceFileCategory,
  setWorkspaceFileKnowledge,
  setWorkspaceFileRetention,
  uploadWorkspaceFiles,
} from '@/api/workspace'

const route = useRoute()

const context = ref({
  workspace_root: '',
  current_work_dir: '',
})

const fileItems = ref([])
const skillLibraryItems = ref([])
const skillLibraryLoading = ref(false)
const retentionFilter = ref('all')
const cleanupModalVisible = ref(false)
const cleanupLoading = ref(false)
const cleanupCandidates = ref([])
const cleanupRetained = ref([])
const cleanupSelectedPaths = ref([])
const trashItems = ref([])
const reviewSelectedPaths = ref([])
const fileViewMode = ref('category')
const categoryStripRef = ref(null)
const semanticCategories = ref([
  { id: 'weekly_reports', label: '知识周报', symbol: '周', accent: 'gold', description: '由固定周报角色汇总知识库资料形成的周期报告' },
  { id: 'project_work', label: '项目与工作', symbol: '项', accent: 'cyan', description: '项目材料、需求、计划、会议与交付内容' },
  { id: 'technology_development', label: '技术与开发', symbol: '码', accent: 'violet', description: '代码、接口、架构、部署与技术说明' },
  { id: 'study_research', label: '学习与研究', symbol: '研', accent: 'blue', description: '论文、课程、实验、知识笔记与研究资料' },
  { id: 'data_reports', label: '数据与报表', symbol: '表', accent: 'green', description: '表格、统计数据、分析报告与可视化结果' },
  { id: 'business_management', label: '业务与管理', symbol: '业', accent: 'amber', description: '客户、销售、运营、财务与管理制度' },
  { id: 'news_reference', label: '新闻与参考', symbol: '讯', accent: 'orange', description: '新闻、网页收藏、外部信源与背景参考' },
  { id: 'creative_media', label: '创作与素材', symbol: '创', accent: 'pink', description: '图片、音视频、文案、设计与创作素材' },
  { id: 'personal_life', label: '个人与生活', symbol: '个', accent: 'teal', description: '个人记录、生活安排与私人资料' },
  { id: 'system_archive', label: '系统与归档', symbol: '档', accent: 'slate', description: '配置、备份、安装包、日志与归档文件' },
  { id: 'uncategorized', label: '待分类', symbol: '待', accent: 'muted', description: '信息不足或尚未完成内容分析的文件' },
])
const activeCategoryId = ref('')
const directoryOptions = ref(['.'])
const selectedBrowseDir = ref('.')
const searchKeyword = ref('')
const fileScope = ref('library')
const activeWorkerId = ref('')
const activeReviewSource = ref('')
const activeReviewTaskId = ref('')
const reviewSourceGroups = ref([])
const reviewTaskGroups = ref([])
const selectedFilePath = ref('')
const uploadInputRef = ref(null)
const moveModalVisible = ref(false)
const moveSourceFile = ref(null)
const moveTargetDir = ref('.')
const moveDirFilter = ref('')
const moveDirectories = ref(['.'])
const consoleLogs = ref([
  '系统已初始化。',
  '文件仓库面板已就绪。',
  '等待归档暂存，或刷新正式区索引...',
])

const loading = reactive({
  context: false,
  files: false,
  action: false,
})

const isBusy = computed(() => loading.context || loading.files || loading.action)
const visibleFileItems = computed(() => {
  if (retentionFilter.value === 'retained') return fileItems.value.filter((item) => Boolean(item.retained))
  if (retentionFilter.value === 'normal') return fileItems.value.filter((item) => !item.retained)
  return fileItems.value
})
const selectedWorkspaceFile = computed(() => fileItems.value.find((item) => item.path === selectedFilePath.value) || null)
const categorySections = computed(() => {
  const grouped = new Map()
  for (const file of visibleFileItems.value) {
    const categoryId = String(file?.semantic_category || 'uncategorized')
    if (!grouped.has(categoryId)) grouped.set(categoryId, [])
    grouped.get(categoryId).push(file)
  }
  const known = new Set(semanticCategories.value.map((item) => item.id))
  const sections = semanticCategories.value
    .map((category) => ({ ...category, files: grouped.get(category.id) || [] }))
    .filter((category) => category.files.length > 0)
  for (const [categoryId, files] of grouped.entries()) {
    if (known.has(categoryId) || !files.length) continue
    sections.push({ id: categoryId, label: files[0]?.semantic_category_label || '其他分类', symbol: '类', accent: 'muted', description: '其他内容分类', files })
  }
  const timeValue = (value) => {
    const stamp = new Date(value || 0).getTime()
    return Number.isNaN(stamp) ? 0 : stamp
  }
  for (const section of sections) {
    section.files = [...section.files].sort((a, b) => timeValue(b.modified_at) - timeValue(a.modified_at))
    section.latest_modified_at = section.files[0]?.modified_at || ''
  }
  return sections.sort((a, b) => timeValue(b.latest_modified_at) - timeValue(a.latest_modified_at))
})
const activeCategorySection = computed(() => (
  categorySections.value.find((section) => section.id === activeCategoryId.value)
  || categorySections.value[0]
  || null
))
const cleanupAllSelected = computed(() => (
  cleanupCandidates.value.length > 0
  && cleanupSelectedPaths.value.length === cleanupCandidates.value.length
))
const reviewAllSelected = computed(() => (
  visibleFileItems.value.length > 0
  && visibleFileItems.value.every((item) => reviewSelectedPaths.value.includes(item.path))
))
const isCurrentWorkFile = computed(() => String(selectedWorkspaceFile.value?.path || '').startsWith('temp/') || String(selectedWorkspaceFile.value?.path || '').startsWith('current_work/'))
const canToggleFileKnowledge = (file) => /^(library|notes|source_hub|weekly_reports)\//.test(String(file?.path || ''))
const canToggleSelectedKnowledge = computed(() => canToggleFileKnowledge(selectedWorkspaceFile.value))
const canBrowseDirectory = computed(() => fileScope.value === 'all')
const filteredMoveDirectories = computed(() => {
  const keyword = String(moveDirFilter.value || '').trim().toLowerCase()
  const rows = Array.isArray(moveDirectories.value) && moveDirectories.value.length
    ? moveDirectories.value
    : directoryOptions.value
  if (!keyword) return rows
  return rows.filter((dir) => String(dir || '').toLowerCase().includes(keyword))
})

const currentScopeLabel = computed(() => {
  if (fileScope.value === 'pending_review') return '待审核收件'
  if (fileScope.value === 'temp' || fileScope.value === 'current_work') return '临时区（不含交换区）'
  if (fileScope.value === 'exchange') return '交换区'
  if (fileScope.value === 'worker_uploads') return 'Worker 收件'
  if (fileScope.value === 'mobile_uploads') return '手机上传'
  if (fileScope.value === 'worker_inbox') return activeWorkerId.value ? `Worker 收件 · ${activeWorkerId.value}` : 'Worker 收件箱'
  if (fileScope.value === 'weekly_reports') return '知识周报'
  if (fileScope.value === 'skills') return '技能库'
  if (fileScope.value === 'source_hub') return '信源入库（旧）'
  if (fileScope.value === 'library') return '正式资料'
  if (fileScope.value === 'notes') return '人工笔记'
  if (fileScope.value === 'recent_imports') return '最近接收'
  return '全部资料'
})

const workspaceId = computed(() => {
  const root = String(context.value.workspace_root || context.value.current_work_dir || '').replace(/\\/g, '/')
  if (!root) return 'F-0000'
  const token = root.split('/').filter(Boolean).pop() || 'FILE'
  let hash = 17
  for (const ch of root) {
    hash = (hash * 31 + ch.charCodeAt(0)) % 10000
  }
  return `${token.toUpperCase().slice(0, 1)}-${String(hash).padStart(4, '0')}`
})

const selectedFileStageLabel = computed(() => {
  const path = String(selectedWorkspaceFile.value?.path || '')
  if (!path) return ''
  if (selectedWorkspaceFile.value?.delivery_status === 'pending_review') return '待仓库审核'
  if (selectedWorkspaceFile.value?.worker_id) return 'Worker 收件'
  if (path.startsWith('temp/') || path.startsWith('current_work/')) return '待归档'
  if (path.startsWith('source_hub/') || path.startsWith('temp/source_hub/') || path.startsWith('current_work/source_hub/')) return '信源入库'
  if (path.startsWith('weekly_reports/')) return '知识周报'
  if (path.startsWith('skills/')) return '技能库'
  if (path.startsWith('notes/')) return '人工笔记'
  if (path.startsWith('library/') || path.startsWith('documents/')) return '正式资料'
  if (!selectedWorkspaceFile.value?.summary) return '待索引'
  return '已入库'
})

const selectedFileRecommendation = computed(() => {
  const file = selectedWorkspaceFile.value
  if (!file) return ''
  const path = String(file.path || '')
  if (file.delivery_status === 'pending_review') {
    return `${file.source_label || '外部交付'} · ${file.task_title || '未命名任务'}。确认内容和分类后，可审核通过并加入正式资料。`
  }
  if (file.worker_id) {
    const expiry = formatDate(file.expires_at)
    return `${file.source_label || '来自 Worker'}。确认内容后可“整理归档”到正式资料，或用“移动”放入指定专题/项目目录；当前到期时间：${expiry}。`
  }
  if (path.startsWith('temp/') || path.startsWith('current_work/')) {
    return '该文件仍位于临时区，适合在确认内容后执行“整理归档”。'
  }
  if (path.startsWith('weekly_reports/')) {
    return '该文件是知识周报/信源周报，可直接打开；需要长期保留时可移入正式资料 library/。'
  }
  if (path.startsWith('source_hub/') || path.startsWith('temp/source_hub/') || path.startsWith('current_work/source_hub/')) {
    return '该文件是旧版信源入库副本，可直接打开；建议后续统一放到知识周报区。'
  }
  if (path.startsWith('notes/')) {
    return '该文件是人工笔记，可直接编辑或引用，也可加入主管知识库。'
  }
  if (!file.summary) {
    return '该文件已进入文件仓库，但还没有完成内容分析，建议点一次「重新分析」。'
  }
  if (file.knowledge_enabled) {
    return '该文件已加入主管知识库，主管可以检索原文并据此回答。'
  }
  return '该文件已经进入正式资料区；如需主管依据其原文回答，请将它加入主管知识库。'
})

const selectedFileMetaRows = computed(() => {
  const file = selectedWorkspaceFile.value
  if (!file) return []
  return [
    { label: '路径', value: file.path || '-' },
    { label: '文件类型', value: `${fileType(file.name)} · ${file.file_type_category || file.category || '其他'}` },
    { label: '内容分类', value: file.semantic_category_label || '待分类' },
    { label: '内容理解', value: summaryStatusLabel(file) },
    { label: '文件定位索引', value: vectorStatusLabel(file) },
    { label: '主管知识库', value: file.knowledge_enabled ? '已加入，可检索原文' : '未加入' },
    ...(file.quality_status
      ? [{ label: '内容核对', value: file.quality_status === 'needs_review' ? `待核对：${file.quality_reason || '信源内容可能不一致'}` : '已通过' }]
      : []),
    { label: '修改时间', value: formatDate(file.modified_at) },
    ...(file.delivery_id
      ? [
          { label: '任务', value: file.task_title || '未命名任务' },
          { label: '来源', value: file.source_label || file.source_name || '-' },
          { label: '审核状态', value: file.delivery_status === 'pending_review' ? '待审核' : file.delivery_status },
        ]
      : []),
    ...(file.worker_id
      ? [
          { label: '来源', value: file.source_label || file.worker_id },
          { label: '收到时间', value: formatDate(file.received_at) },
          { label: '到期时间', value: formatDate(file.expires_at) },
        ]
      : []),
  ]
})

const formatDate = (value) => {
  if (!value) return '-'
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return String(value)
  return date.toLocaleString('zh-CN', { hour12: false })
}

const summaryStatusLabel = (file) => {
  const status = String(file?.summary_status || '').toLowerCase()
  const generation = String(file?.summary_generation || '').toLowerCase()
  if (status === 'failed') return '理解失败'
  if (generation === 'fallback') return '基础摘要（待深度理解）'
  if (status === 'ready' || status === 'needs_review') return '已理解'
  if (status === 'extracting') return '正在理解'
  return file?.summary ? '已有摘要' : '待理解'
}

const vectorStatusLabel = (file) => {
  const status = String(file?.vector_status || '').toLowerCase()
  if (status === 'indexed') return '已建立'
  if (status === 'failed') return '索引失败'
  if (status === 'indexing') return '正在索引'
  return '待索引'
}

const fileIndexState = (file) => {
  const summaryStatus = String(file?.summary_status || '').toLowerCase()
  const summaryGeneration = String(file?.summary_generation || '').toLowerCase()
  const vectorStatus = String(file?.vector_status || '').toLowerCase()
  const qualityStatus = String(file?.quality_status || '').toLowerCase()
  if (qualityStatus === 'needs_review') {
    return { className: 'fallback', label: file?.quality_reason || '信源内容待核对' }
  }
  if (summaryStatus === 'failed' || vectorStatus === 'failed') {
    return { className: 'failed', label: `${summaryStatusLabel(file)} · ${vectorStatusLabel(file)}` }
  }
  if (summaryGeneration === 'fallback') {
    return { className: 'fallback', label: `${summaryStatusLabel(file)} · ${vectorStatusLabel(file)}` }
  }
  if ((summaryStatus === 'ready' || summaryStatus === 'needs_review') && vectorStatus === 'indexed') {
    return { className: 'on', label: '已完成内容分析并建立文件定位索引' }
  }
  if (summaryStatus === 'extracting' || vectorStatus === 'indexing') {
    return { className: 'working', label: `${summaryStatusLabel(file)} · ${vectorStatusLabel(file)}` }
  }
  return { className: '', label: `${summaryStatusLabel(file)} · ${vectorStatusLabel(file)}` }
}

const formatRelative = (value) => {
  if (!value) return '-'
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return formatDate(value)
  const diff = Date.now() - date.getTime()
  const minute = 60 * 1000
  const hour = 60 * minute
  const day = 24 * hour
  if (diff < minute) return '刚刚'
  if (diff < hour) return `${Math.floor(diff / minute)} 分钟前`
  if (diff < day) return `${Math.floor(diff / hour)} 小时前`
  if (diff < 2 * day) return '昨天'
  return `${Math.floor(diff / day)} 天前`
}

const formatSize = (value) => {
  const bytes = Number(value || 0)
  if (!Number.isFinite(bytes) || bytes <= 0) return '0 B'
  const units = ['B', 'KB', 'MB', 'GB']
  const index = Math.min(units.length - 1, Math.floor(Math.log(bytes) / Math.log(1024)))
  const amount = bytes / (1024 ** index)
  return `${amount >= 10 || index === 0 ? amount.toFixed(0) : amount.toFixed(1)} ${units[index]}`
}

const fileType = (name) => {
  const ext = String(name || '').split('.').pop()?.toUpperCase() || ''
  if (!ext || ext === String(name || '')) return '文件'
  return ext
}

const FILE_TYPE_GROUPS = {
  doc: new Set(['TXT', 'MD', 'RTF', 'DOC', 'DOCX', 'PDF']),
  data: new Set(['CSV', 'TSV', 'XLS', 'XLSX', 'JSON', 'XML', 'YAML', 'YML']),
  code: new Set(['PY', 'JS', 'TS', 'VUE', 'JAVA', 'CPP', 'C', 'GO', 'RS', 'SH', 'BAT', 'PS1', 'HTML', 'CSS', 'SQL']),
  image: new Set(['PNG', 'JPG', 'JPEG', 'GIF', 'WEBP', 'SVG', 'BMP']),
  media: new Set(['MP4', 'MOV', 'AVI', 'MKV', 'WEBM', 'MP3', 'WAV']),
  archive: new Set(['ZIP', 'RAR', '7Z', 'TAR', 'GZ']),
}

const fileTypeClass = (name) => {
  const type = fileType(name)
  if (FILE_TYPE_GROUPS.doc.has(type)) return 'type-doc'
  if (FILE_TYPE_GROUPS.data.has(type)) return 'type-data'
  if (FILE_TYPE_GROUPS.code.has(type)) return 'type-code'
  if (FILE_TYPE_GROUPS.image.has(type)) return 'type-image'
  if (FILE_TYPE_GROUPS.media.has(type)) return 'type-media'
  if (FILE_TYPE_GROUPS.archive.has(type)) return 'type-archive'
  return 'type-other'
}

const shortPath = (path) => {
  const text = String(path || '').trim()
  if (!text) return ''
  const parts = text.replace(/\\/g, '/').split('/').filter(Boolean)
  return parts.slice(-3).join('/')
}

const pushLog = (text) => {
  const stamp = new Date().toLocaleTimeString('zh-CN', { hour12: false })
  consoleLogs.value = [`${stamp}  ${text}`, ...consoleLogs.value].slice(0, 40)
}

const scrollCategoryStrip = (direction) => {
  const strip = categoryStripRef.value
  if (!strip) return
  strip.scrollBy({ left: direction * Math.max(180, strip.clientWidth * 0.82), behavior: 'smooth' })
}

const handleCategoryWheel = (event) => {
  const strip = categoryStripRef.value
  if (!strip || strip.scrollWidth <= strip.clientWidth) return
  const horizontalDelta = Math.abs(event.deltaX) > Math.abs(event.deltaY) ? event.deltaX : event.deltaY
  if (!horizontalDelta) return
  event.preventDefault()
  strip.scrollLeft += horizontalDelta
}

const focusCategory = (categoryId, event = null) => {
  activeCategoryId.value = categoryId
  event?.currentTarget?.scrollIntoView({ behavior: 'smooth', block: 'nearest', inline: 'center' })
}

const resolveWorkspaceAbsolutePath = (relativePath) => {
  const root = String(context.value.workspace_root || '').replace(/\\/g, '/').replace(/\/+$/, '')
  const rel = String(relativePath || '').replace(/\\/g, '/').replace(/^\/+/, '')
  if (!root) return rel
  return rel ? `${root}/${rel}` : root
}

const copyTextToClipboard = async (text) => {
  const content = String(text || '')
  if (!content) return
  if (typeof navigator !== 'undefined' && navigator.clipboard?.writeText) {
    await navigator.clipboard.writeText(content)
    return
  }

  const textarea = document.createElement('textarea')
  textarea.value = content
  textarea.setAttribute('readonly', 'readonly')
  textarea.style.position = 'fixed'
  textarea.style.opacity = '0'
  document.body.appendChild(textarea)
  textarea.select()
  document.execCommand('copy')
  document.body.removeChild(textarea)
}

const openWorkspaceItem = async (file = selectedWorkspaceFile.value) => {
  if (!file) {
    message.warning('\u8bf7\u5148\u9009\u4e2d\u6587\u4ef6')
    return
  }
  loading.action = true
  try {
    await openWorkspaceFile({ path: file.path })
    pushLog(`\u5df2\u6253\u5f00 ${file.name}`)
  } catch (error) {
    message.error(`\u6253\u5f00\u5931\u8d25\uff1a${file.name}`)
    pushLog(`\u6253\u5f00\u5931\u8d25\uff1a${file.name}`)
  } finally {
    loading.action = false
  }
}

const openSelectedFile = async () => {
  await openWorkspaceItem(selectedWorkspaceFile.value)
}

const revealSelectedFile = async () => {
  const file = selectedWorkspaceFile.value
  if (!file) {
    message.warning('\u8bf7\u5148\u9009\u4e2d\u6587\u4ef6')
    return
  }
  loading.action = true
  try {
    await revealWorkspaceFile({ path: file.path })
    pushLog(`\u5df2\u6253\u5f00\u4f4d\u7f6e ${file.name}`)
  } catch (error) {
    message.error(`\u6253\u5f00\u4f4d\u7f6e\u5931\u8d25\uff1a${file.name}`)
    pushLog(`\u6253\u5f00\u4f4d\u7f6e\u5931\u8d25\uff1a${file.name}`)
  } finally {
    loading.action = false
  }
}

const copySelectedFilePath = async () => {
  const file = selectedWorkspaceFile.value
  if (!file) {
    message.warning('\u8bf7\u5148\u9009\u4e2d\u6587\u4ef6')
    return
  }
  try {
    await copyTextToClipboard(resolveWorkspaceAbsolutePath(file.path))
    message.success('\u5df2\u590d\u5236\u8def\u5f84')
    pushLog(`\u5df2\u590d\u5236\u8def\u5f84 ${file.name}`)
  } catch (error) {
    message.error('\u590d\u5236\u8def\u5f84\u5931\u8d25')
    pushLog(`\u590d\u5236\u8def\u5f84\u5931\u8d25\uff1a${file.name}`)
  }
}

const toggleFileKnowledge = async (file = selectedWorkspaceFile.value) => {
  if (!file) return
  const enabled = !Boolean(file.knowledge_enabled)
  loading.action = true
  try {
    const data = await setWorkspaceFileKnowledge({ path: file.path, enabled })
    file.knowledge_enabled = Boolean(data?.item?.enabled)
    message.success(file.knowledge_enabled ? '已加入主管知识库' : '已移出主管知识库')
    pushLog(`${file.name} ${file.knowledge_enabled ? '已加入' : '已移出'}主管知识库。`)
  } catch (error) {
    message.error(enabled ? '加入知识库失败' : '移出知识库失败')
    pushLog(`${file.name} 主管知识库状态更新失败。`)
  } finally {
    loading.action = false
  }
}

const chooseUploadFiles = () => {
  if (isBusy.value) return
  uploadInputRef.value?.click()
}

const handleUploadFiles = async (event) => {
  const files = Array.from(event?.target?.files || [])
  if (!files.length) return

  loading.action = true
  try {
    const formData = new FormData()
    formData.append('destination', 'library')
    files.forEach((file) => formData.append('files', file))
    const data = await uploadWorkspaceFiles(formData)
    const uploaded = Number(data?.uploaded_count || 0)
    const failed = Number(data?.failed_count || 0)
    if (uploaded > 0 && failed === 0) {
      message.success(`已上传到正式资料 library：${uploaded} 个文件`)
      pushLog(`已上传到 library：${uploaded} 个文件。`)
    } else if (uploaded > 0) {
      message.warning(`已上传 ${uploaded} 个文件，${failed} 个失败`)
      pushLog(`上传完成：${uploaded} 成功，${failed} 失败。`)
    } else {
      message.error('上传失败')
      pushLog('上传失败。')
    }
    fileScope.value = 'recent_imports'
    selectedBrowseDir.value = '.'
    selectedFilePath.value = ''
    await loadFiles()
  } catch (error) {
    message.error('上传文件失败')
    pushLog('上传文件失败。')
  } finally {
    loading.action = false
    if (event?.target) event.target.value = ''
  }
}

const applyFileScope = async (nextScope) => {
  const scope = String(nextScope || 'all').trim() || 'all'
  fileScope.value = scope
  activeWorkerId.value = ''
  activeReviewSource.value = ''
  activeReviewTaskId.value = ''
  if (scope === 'temp' || scope === 'current_work') {
    selectedBrowseDir.value = 'temp'
  } else if (scope === 'exchange') {
    selectedBrowseDir.value = 'temp/exchange'
  } else if (scope === 'worker_uploads') {
    selectedBrowseDir.value = 'temp/worker_uploads'
  } else if (scope === 'mobile_uploads') {
    selectedBrowseDir.value = 'temp/mobile_uploads'
  } else if (scope === 'weekly_reports') {
    selectedBrowseDir.value = 'weekly_reports'
  } else if (scope === 'skills') {
    selectedBrowseDir.value = 'skills'
  } else if (scope === 'source_hub') {
    selectedBrowseDir.value = 'source_hub'
  } else if (scope === 'library') {
    selectedBrowseDir.value = 'library'
  } else if (scope === 'notes') {
    selectedBrowseDir.value = 'notes'
  } else if (scope === 'recent_imports') {
    selectedBrowseDir.value = '.'
  } else {
    selectedBrowseDir.value = '.'
  }
  selectedFilePath.value = ''
  reviewSelectedPaths.value = []
  await loadFiles()
}

const applyReviewInbox = async (source = '', taskId = '') => {
  fileScope.value = 'pending_review'
  activeWorkerId.value = ''
  activeReviewSource.value = String(source || '').trim()
  activeReviewTaskId.value = String(taskId || '').trim()
  selectedBrowseDir.value = '.'
  selectedFilePath.value = ''
  reviewSelectedPaths.value = []
  await loadFiles()
}

const applyWorkerInbox = async (workerId = '') => {
  fileScope.value = 'worker_inbox'
  activeWorkerId.value = String(workerId || '').trim()
  activeReviewSource.value = ''
  activeReviewTaskId.value = ''
  selectedBrowseDir.value = 'temp/worker_uploads'
  selectedFilePath.value = ''
  reviewSelectedPaths.value = []
  await loadFiles()
}

const loadContext = async () => {
  loading.context = true
  try {
    const data = await getWorkspaceContext()
    context.value = data || {}
  } catch (error) {
    message.error('加载文件仓库上下文失败')
    pushLog('加载文件仓库上下文失败。')
  } finally {
    loading.context = false
  }
}

const loadSemanticCategories = async () => {
  try {
    const data = await getWorkspaceCategories()
    if (Array.isArray(data?.items) && data.items.length) {
      semanticCategories.value = data.items
    }
  } catch (error) {
    pushLog('分类目录加载失败，已使用本地默认分类。')
  }
}

const loadFiles = async () => {
  loading.files = true
  if (fileScope.value === 'skills') {
    skillLibraryLoading.value = true
    try {
      const data = await listWorkspaceSkillCatalog({ target_context: 'temp' })
      skillLibraryItems.value = Array.isArray(data?.items) ? data.items : []
      fileItems.value = []
    } catch (error) {
      skillLibraryItems.value = []
      message.error('加载技能库失败')
    } finally {
      skillLibraryLoading.value = false
      loading.files = false
    }
    return
  }
  try {
    const data = await getWorkspaceFiles({
      search: searchKeyword.value.trim() || undefined,
      limit: 500,
      dir: selectedBrowseDir.value || '.',
      scope: fileScope.value || 'all',
      worker_id: fileScope.value === 'worker_inbox' && activeWorkerId.value ? activeWorkerId.value : undefined,
      delivery_source: fileScope.value === 'pending_review' && activeReviewSource.value ? activeReviewSource.value : undefined,
      task_id: fileScope.value === 'pending_review' && activeReviewTaskId.value ? activeReviewTaskId.value : undefined,
    })
    fileItems.value = Array.isArray(data?.items) ? data.items : []
    const availableReviewPaths = new Set(fileItems.value.map((item) => item.path))
    reviewSelectedPaths.value = reviewSelectedPaths.value.filter((path) => availableReviewPaths.has(path))
    const dirs = Array.isArray(data?.directories) ? data.directories : []
    directoryOptions.value = dirs.length ? dirs : ['.']
    fileScope.value = String(data?.selected_scope || fileScope.value || 'all')
    activeWorkerId.value = String(data?.selected_worker_id || (fileScope.value === 'worker_inbox' ? activeWorkerId.value : '') || '')
    activeReviewSource.value = String(data?.selected_delivery_source || (fileScope.value === 'pending_review' ? activeReviewSource.value : '') || '')
    activeReviewTaskId.value = String(data?.selected_task_id || (fileScope.value === 'pending_review' ? activeReviewTaskId.value : '') || '')
    reviewSourceGroups.value = Array.isArray(data?.review_groups?.sources) ? data.review_groups.sources : []
    reviewTaskGroups.value = Array.isArray(data?.review_groups?.tasks) ? data.review_groups.tasks : []
    const selected = String(data?.selected_dir || selectedBrowseDir.value || '.')
    selectedBrowseDir.value = selected || '.'
    if (selectedBrowseDir.value !== '.' && !directoryOptions.value.includes(selectedBrowseDir.value)) {
      directoryOptions.value = [selectedBrowseDir.value, ...directoryOptions.value]
    }
    if (!selectedFilePath.value && fileItems.value.length > 0) {
      selectedFilePath.value = fileItems.value[0].path
    } else if (selectedFilePath.value && !fileItems.value.some((item) => item.path === selectedFilePath.value)) {
      selectedFilePath.value = fileItems.value[0]?.path || ''
    }
    pushLog(`文件列表已刷新（${fileItems.value.length}）。`)
  } catch (error) {
    message.error('加载文件列表失败')
    pushLog('加载文件列表失败。')
  } finally {
    loading.files = false
  }
}

const refreshAll = async () => {
  await Promise.all([loadContext(), loadSemanticCategories(), loadFiles()])
}

const updateSelectedFileCategory = async (semanticCategory) => {
  const file = selectedWorkspaceFile.value
  if (!file?.path) return
  loading.action = true
  try {
    const data = await setWorkspaceFileCategory({
      path: file.path,
      semantic_category: semanticCategory,
    })
    const updated = data?.item
    if (updated?.path) {
      fileItems.value = fileItems.value.map((item) => item.path === updated.path ? { ...item, ...updated } : item)
    } else {
      await loadFiles()
    }
    const label = semanticCategories.value.find((item) => item.id === semanticCategory)?.label || semanticCategory
    message.success(`已归类到「${label}」`)
    pushLog(`已手动调整 ${file.name} 的内容分类：${label}`)
  } catch (error) {
    message.error('修改内容分类失败')
    pushLog(`修改内容分类失败：${file.name}`)
  } finally {
    loading.action = false
  }
}

const toggleFileRetention = async (file) => {
  if (!file?.path || loading.action) return
  loading.action = true
  try {
    const data = await setWorkspaceFileRetention({
      path: file.path,
      retained: !Boolean(file.retained),
    })
    const updated = data?.item || { retained: !Boolean(file.retained) }
    fileItems.value = fileItems.value.map((item) => (
      item.path === file.path ? { ...item, ...updated } : item
    ))
    message.success(updated.retained ? '已设为长期保留' : '已取消长期保留')
    pushLog(`${updated.retained ? '长期保留' : '取消保留'}：${file.name}`)
    if (cleanupModalVisible.value) await loadCleanupCandidates()
  } catch (error) {
    const msg = error?.response?.data?.error || error?.message || '更新失败'
    message.error(`保留状态更新失败：${msg}`)
  } finally {
    loading.action = false
  }
}

const loadCleanupCandidates = async () => {
  cleanupLoading.value = true
  try {
    const data = await getWorkspaceCleanupCandidates({ limit: 500, include_retained: true })
    cleanupCandidates.value = Array.isArray(data?.items) ? data.items : []
    cleanupRetained.value = Array.isArray(data?.retained_items) ? data.retained_items : []
    const available = new Set(cleanupCandidates.value.map((item) => item.path))
    cleanupSelectedPaths.value = cleanupSelectedPaths.value.filter((path) => available.has(path))
  } catch (error) {
    message.error('读取清理候选失败')
    cleanupCandidates.value = []
    cleanupRetained.value = []
  } finally {
    cleanupLoading.value = false
  }
}

const loadTrashItems = async () => {
  try {
    const data = await getWorkspaceTrash({ limit: 100 })
    trashItems.value = Array.isArray(data?.items) ? data.items : []
  } catch (error) {
    trashItems.value = []
  }
}

const openCleanupWindow = async () => {
  cleanupModalVisible.value = true
  cleanupSelectedPaths.value = []
  await Promise.all([loadCleanupCandidates(), loadTrashItems()])
}

const restoreTrashItem = async (item) => {
  if (!item?.trash_id) return
  cleanupLoading.value = true
  try {
    const data = await restoreWorkspaceTrash({ trash_id: item.trash_id })
    message.success(`已恢复：${data?.item?.restored_path || item.name}`)
    await Promise.all([loadFiles(), loadCleanupCandidates(), loadTrashItems()])
  } catch (error) {
    message.error(error?.response?.data?.error || '恢复失败')
  } finally {
    cleanupLoading.value = false
  }
}

const purgeExpiredTrashItems = async () => {
  cleanupLoading.value = true
  try {
    const data = await purgeWorkspaceTrash({ expired_only: true })
    message.success(`已永久清除 ${Array.isArray(data?.purged) ? data.purged.length : 0} 个到期文件`)
    await loadTrashItems()
  } catch (error) {
    message.error('清理回收站失败')
  } finally {
    cleanupLoading.value = false
  }
}

const closeCleanupWindow = () => {
  if (cleanupLoading.value) return
  cleanupModalVisible.value = false
  cleanupSelectedPaths.value = []
}

const toggleAllCleanupCandidates = () => {
  cleanupSelectedPaths.value = cleanupAllSelected.value
    ? []
    : cleanupCandidates.value.map((item) => item.path)
}

const toggleAllReviewFiles = () => {
  reviewSelectedPaths.value = reviewAllSelected.value
    ? []
    : visibleFileItems.value.map((item) => item.path)
}

const approveSelectedReviewFiles = async () => {
  const paths = [...reviewSelectedPaths.value]
  if (!paths.length) return
  loading.action = true
  try {
    const data = await archiveWorkspaceFiles({ paths })
    const moved = Number(data?.result?.count || 0)
    const failed = Array.isArray(data?.result?.errors) ? data.result.errors.length : 0
    message.success(`已收录 ${moved} 个文件${failed ? `，${failed} 个失败` : ''}`)
    pushLog(`批量审核通过：收录 ${moved}，失败 ${failed}`)
    reviewSelectedPaths.value = []
    await loadFiles()
  } catch (error) {
    const text = error?.response?.data?.error || error?.message || '批量收录失败'
    message.error(text)
  } finally {
    loading.action = false
  }
}

const rejectSelectedReviewFiles = () => {
  const paths = [...reviewSelectedPaths.value]
  if (!paths.length) return
  let reason = ''
  Modal.confirm({
    title: `驳回 ${paths.length} 个待审核文件`,
    content: () => h('textarea', {
      class: 'review-reason-input',
      placeholder: '填写驳回原因（会保存在交付记录中）',
      onInput: (event) => { reason = String(event?.target?.value || '') },
    }),
    okText: '确认驳回',
    okType: 'danger',
    cancelText: '取消',
    onOk: async () => {
      loading.action = true
      try {
        const data = await rejectWorkspaceFiles({ paths, reason: reason.trim() || '仓库审核拒绝' })
        const rejected = Number(data?.rejected_count || 0)
        const skipped = Array.isArray(data?.skipped) ? data.skipped.length : 0
        message.success(`已驳回 ${rejected} 个文件${skipped ? `，跳过 ${skipped} 个` : ''}`)
        pushLog(`批量驳回：${rejected}，跳过 ${skipped}`)
        reviewSelectedPaths.value = []
        await loadFiles()
      } finally {
        loading.action = false
      }
    },
  })
}

const confirmCleanupBatch = () => {
  const paths = [...cleanupSelectedPaths.value]
  if (!paths.length) return
  const selectedSize = cleanupCandidates.value
    .filter((item) => paths.includes(item.path))
    .reduce((sum, item) => sum + Number(item.size || 0), 0)
  Modal.confirm({
    title: `将 ${paths.length} 个文件移入回收站`,
    content: `预计释放正式仓库空间 ${formatSize(selectedSize)}。文件可在保留期限内恢复，确认继续吗？`,
    okText: '移入回收站',
    okType: 'danger',
    cancelText: '取消',
    onOk: async () => {
      cleanupLoading.value = true
      try {
        const data = await deleteWorkspaceCleanupBatch({ paths })
        const deletedCount = Array.isArray(data?.deleted) ? data.deleted.length : 0
        const skippedCount = Array.isArray(data?.skipped) ? data.skipped.length : 0
        message.success(`已将 ${deletedCount} 个文件移入回收站${skippedCount ? `，跳过 ${skippedCount} 个` : ''}`)
        pushLog(`快捷清理完成：移入回收站 ${deletedCount}，跳过 ${skippedCount}`)
        cleanupSelectedPaths.value = []
        await Promise.all([loadFiles(), loadCleanupCandidates(), loadTrashItems()])
      } catch (error) {
        message.error('批量清理失败')
      } finally {
        cleanupLoading.value = false
      }
    },
  })
}

const handleBrowseDirChange = async (dir) => {
  fileScope.value = 'all'
  selectedBrowseDir.value = String(dir || '.').trim() || '.'
  selectedFilePath.value = ''
  await loadFiles()
}

const triggerOrganize = async () => {
  loading.action = true
  try {
    const data = await organizeWorkspaceFiles()
    const result = data?.result || data || {}
    if (data?.success || result?.success) {
      const detail =
        result?.message ||
        `扫描 ${result?.scanned ?? '-'}，刷新 ${result?.registered_or_refreshed ?? '-'}，清理 ${
          (result?.removed_unmanaged_summaries || 0) + (result?.removed_missing_summaries || 0)
        }`
      message.success('索引已刷新')
      pushLog(`索引维护完成：${detail}`)
    } else {
      message.warning('索引刷新返回异常，请检查日志')
      pushLog('索引刷新返回异常。')
    }
    await loadFiles()
  } catch (error) {
    message.error('刷新索引失败')
    pushLog('刷新索引失败。')
  } finally {
    loading.action = false
  }
}

const loadMoveDirectories = async () => {
  try {
    const data = await getWorkspaceDirectories()
    const dirs = Array.isArray(data?.directories) ? data.directories : []
    moveDirectories.value = dirs.length ? dirs : (directoryOptions.value.length ? directoryOptions.value : ['.'])
  } catch (error) {
    moveDirectories.value = directoryOptions.value.length ? directoryOptions.value : ['.']
  }
}

const openMovePicker = async (file) => {
  if (!file?.path) {
    message.warning('请先选中文件')
    return
  }
  selectedFilePath.value = file.path
  moveSourceFile.value = file
  const parent = String(file.dir || file.path || '.').replace(/\\/g, '/')
  const parentDir = parent.includes('/') ? parent.slice(0, parent.lastIndexOf('/')) || '.' : '.'
  moveTargetDir.value = parentDir === file.path ? '.' : parentDir
  moveDirFilter.value = ''
  moveModalVisible.value = true
  await loadMoveDirectories()
}

const closeMovePicker = () => {
  moveModalVisible.value = false
  moveSourceFile.value = null
  moveDirFilter.value = ''
}

const confirmMovePicker = async () => {
  const file = moveSourceFile.value
  if (!file?.path) {
    message.warning('请先选中文件')
    return
  }
  const targetDir = String(moveTargetDir.value || '.').trim() || '.'
  loading.action = true
  try {
    const data = await moveWorkspaceFile({
      from: file.path,
      to_dir: targetDir,
      auto_organize: false,
    })
    message.success(`已移动：${file.name}`)
    pushLog(`已移动 ${file.name} -> ${data?.to || targetDir}`)
    selectedFilePath.value = data?.to || ''
    closeMovePicker()
    await loadFiles()
  } catch (error) {
    const msg = error?.response?.data?.error || error?.message || file.name
    message.error(`移动失败：${msg}`)
    pushLog(`移动失败：${file.name}`)
  } finally {
    loading.action = false
  }
}

const renameWorkspaceItem = async (file) => {
  if (!file?.path) {
    message.warning('请先选中文件')
    return
  }
  selectedFilePath.value = file.path
  const input = window.prompt('输入新文件名（仅文件名，不含路径）', String(file.name || ''))
  if (input === null) return
  const name = String(input || '').trim()
  if (!name) {
    message.warning('文件名不能为空')
    return
  }
  if (name.includes('/') || name.includes('\\')) {
    message.warning('请只填写文件名，不要包含路径')
    return
  }
  if (name === file.name) return
  loading.action = true
  try {
    const data = await renameWorkspaceFile({ path: file.path, new_name: name })
    message.success(`已重命名为：${name}`)
    pushLog(`已重命名 ${file.path} -> ${data?.to || name}`)
    selectedFilePath.value = data?.to || ''
    await loadFiles()
  } catch (error) {
    const msg = error?.response?.data?.error || error?.message || name
    message.error(`重命名失败：${msg}`)
    pushLog(`重命名失败：${file.name}`)
  } finally {
    loading.action = false
  }
}

const archiveSelectedFile = async () => {
  const file = selectedWorkspaceFile.value
  if (!file || !isCurrentWorkFile.value) {
    message.warning('请选择待处理区中的文件')
    return
  }
  loading.action = true
  try {
    if (String(file.path || '').startsWith('temp/exchange/')) {
      await promoteExchangeFile({ path: file.path })
      message.success(`已放入正式资料：${file.name}`)
      pushLog(`交换区入库：${file.name}`)
      await loadFiles()
      return
    }
    const data = await archiveWorkspaceFiles({
      path: file.path,
    })
    const movedCount = Number(data?.result?.count || 0)
    message.success(`已归档到正式资料：${file.name}`)
    pushLog(`已归档到 library：${file.name}（${movedCount}）`)
    await loadFiles()
  } catch (error) {
    message.error(`归档失败：${file.name}`)
    pushLog(`归档失败：${file.name}`)
  } finally {
    loading.action = false
  }
}

const deleteWorkspaceItem = (file) => {
  if (!file?.path) {
    message.warning('请先选中文件')
    return
  }
  selectedFilePath.value = file.path
  Modal.confirm({
    title: '删除文件',
    content: `确认删除 ${file.name} 吗？`,
    okText: '删除',
    okType: 'danger',
    cancelText: '取消',
    onOk: async () => {
      loading.action = true
      try {
        await deleteWorkspaceFile({ path: file.path })
        message.success(`已删除：${file.name}`)
        pushLog(`已删除 ${file.name}`)
        if (selectedFilePath.value === file.path) {
          selectedFilePath.value = ''
        }
        await loadFiles()
      } catch (error) {
        message.error(`删除失败：${file.name}`)
        pushLog(`删除失败：${file.name}`)
      } finally {
        loading.action = false
      }
    },
  })
}

onMounted(async () => {
  const requestedScope = String(route.query.scope || '').trim()
  const requestedWorker = String(route.query.worker_id || '').trim()
  if (requestedScope === 'worker_inbox') {
    fileScope.value = 'worker_inbox'
    activeWorkerId.value = requestedWorker
    selectedBrowseDir.value = 'temp/worker_uploads'
  }
  await refreshAll()
})
</script>

<style lang="less" scoped>
.workspace-shell {
  --bg-main: var(--tech-bg-1);
  --bg-panel: var(--tech-bg-2);
  --bg-soft: var(--tech-bg-3);
  --line: var(--tech-border);
  --line-strong: var(--tech-border-blue);
  --text-main: var(--tech-text);
  --text-soft: var(--tech-text-muted);
  --text-dim: var(--tech-text-faint);
  --accent: var(--tech-blue);
  --good: var(--tech-cyan);
  height: 100dvh;
  min-height: 0;
  display: flex;
  flex-direction: column;
  min-width: 0;
  padding: 0;
  box-sizing: border-box;
  color: var(--text-main);
  background: var(--tech-app-bg);
  border: 0;
  overflow: hidden;
}

.topbar {
  flex: 0 0 auto;
  min-height: 76px;
  border: 0;
  border-bottom: 1px solid var(--line);
  border-radius: 0;
  background: rgba(18, 28, 41, 0.86);
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 14px 18px;
}

.brand {
  display: flex;
  align-items: center;
  gap: 12px;
}

.logo {
  width: 34px;
  height: 34px;
  border-radius: 8px;
  display: grid;
  place-items: center;
  font-weight: 700;
  font-size: 19px;
  color: #d9f4ff;
  background: linear-gradient(140deg, rgba(37, 156, 178, 0.96), rgba(65, 196, 143, 0.86));
}

.workspace-id {
  margin: 0;
  font-size: 13px;
  letter-spacing: 0.06em;
}

.workspace-hint {
  margin: 1px 0 0;
  font-size: 11px;
  color: var(--text-dim);
}

.top-actions {
  display: flex;
  gap: 10px;
  align-items: center;
}

.search-input {
  width: 320px;
  height: 36px;
  border-radius: 9px;
  border: 1px solid var(--line);
  background: rgba(10, 21, 38, 0.88);
  color: var(--text-main);
  padding: 0 12px;
  font-size: 14px;
}

.search-input:focus {
  outline: none;
  border-color: var(--line-strong);
}

.icon-btn {
  border: 1px solid var(--line);
  border-radius: 9px;
  background: rgba(14, 26, 44, 0.9);
  color: var(--text-main);
  height: 36px;
  padding: 0 13px;
  cursor: pointer;
}

.workspace-grid {
  flex: 1;
  min-height: 0;
  margin-top: 0;
  display: grid;
  grid-template-columns: 280px minmax(0, 1fr) 330px;
  gap: 0;
  border: 0;
  border-radius: 0;
  overflow: hidden;
}

.pipeline {
  background: linear-gradient(180deg, #0d1622, #101a27);
  border-right: 1px solid var(--line);
  min-height: 0;
  display: flex;
  flex-direction: column;
}

.lane-head {
  height: 68px;
  padding: 0 16px;
  display: flex;
  align-items: center;
  justify-content: space-between;
  border-bottom: 1px solid var(--line);
}

.lane-head h2 {
  margin: 0;
  font-size: 21px;
  font-weight: 600;
  letter-spacing: 0.04em;
  color: #55d7e5;
}

.icon-circle {
  width: 28px;
  height: 28px;
  border-radius: 50%;
  border: 1px solid var(--line);
  background: rgba(12, 26, 46, 0.86);
  color: #d7ecff;
  cursor: pointer;
}

.pipeline-summary {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 8px;
  padding: 10px;
  border-bottom: 1px solid var(--line);
}

.summary-card {
  border: 1px solid rgba(118, 163, 221, 0.2);
  border-radius: 8px;
  background: rgba(15, 29, 49, 0.84);
  padding: 10px;
  display: grid;
  gap: 4px;
}

.summary-card strong {
  font-size: 22px;
  color: #f0f8ff;
}

.summary-card span {
  font-size: 12px;
  color: var(--text-dim);
}

.scope-card-list {
  flex: 1;
  min-height: 0;
  overflow: auto;
  padding: 10px;
  display: grid;
  align-content: start;
  gap: 8px;
}

.lane-card {
  border: 1px solid rgba(118, 163, 221, 0.24);
  border-radius: 8px;
  background: rgba(21, 35, 58, 0.84);
  padding: 10px;
  cursor: pointer;
}

.lane-card.selected {
  border-color: rgba(102, 207, 251, 0.82);
  background: rgba(20, 47, 76, 0.92);
  box-shadow: inset 0 0 0 1px rgba(84, 199, 247, 0.18);
}

.worker-inbox-card {
  border-color: rgba(86, 218, 229, 0.4);
  background: linear-gradient(110deg, rgba(16, 62, 79, 0.85), rgba(21, 35, 58, 0.84));
}

.lane-title {
  font-size: 16px;
  font-weight: 600;
  line-height: 1.2;
  color: #e5f1ff;
}

.lane-meta {
  margin-top: 4px;
  font-size: 12px;
  color: var(--text-dim);
}

.worker-groups {
  max-height: 142px;
  overflow: auto;
  padding: 8px 10px 10px;
  border-top: 1px solid var(--line);
  display: grid;
  gap: 5px;
}

.worker-groups-title {
  padding: 0 3px 2px;
  color: var(--text-dim);
  font-size: 11px;
}

.worker-group-btn {
  width: 100%;
  min-width: 0;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  padding: 6px 8px;
  border: 1px solid rgba(88, 190, 214, 0.25);
  border-radius: 6px;
  color: #cfeef4;
  background: rgba(14, 37, 52, 0.72);
  cursor: pointer;
}

.worker-group-btn span { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.worker-group-btn strong { color: #ffd071; font-size: 12px; }
.worker-group-btn.active { border-color: rgba(97, 225, 236, 0.78); background: rgba(22, 91, 106, 0.68); }

.mini-action {
  margin-top: 8px;
  border: 1px solid rgba(92, 183, 242, 0.45);
  border-radius: 8px;
  background: rgba(14, 39, 63, 0.75);
  color: #d7efff;
  padding: 3px 10px;
  font-size: 12px;
  cursor: pointer;
}

.lane-footer {
  height: 40px;
  border-top: 1px solid var(--line);
  padding: 0 14px;
  display: flex;
  align-items: center;
  gap: 8px;
  font-size: 13px;
  color: #8cb4e8;
}

.status-dot {
  width: 8px;
  height: 8px;
  border-radius: 50%;
  background: #2fda7f;
}

.files-area {
  background: rgba(15, 24, 36, 0.96);
  border-right: 1px solid var(--line);
  min-width: 0;
  min-height: 0;
  display: flex;
  flex-direction: column;
}

.files-head {
  min-height: 68px;
  border-bottom: 1px solid var(--line);
  display: flex;
  justify-content: space-between;
  align-items: center;
  padding: 0 18px;
  gap: 10px;
}

.files-title {
  color: #eff7ff;
  font-size: 22px;
  font-weight: 700;
  line-height: 1.2;
}

.files-heading {
  min-width: 0;
  display: flex;
  align-items: center;
  gap: 14px;
}

.view-switch {
  display: inline-flex;
  padding: 3px;
  border: 1px solid rgba(122, 164, 213, 0.3);
  border-radius: 9px;
  background: rgba(5, 15, 27, 0.7);
}

.view-switch button {
  height: 28px;
  border: 0;
  border-radius: 6px;
  padding: 0 11px;
  background: transparent;
  color: #8faaca;
  font-size: 12px;
  cursor: pointer;
}

.view-switch button.active {
  color: #e9fbff;
  background: linear-gradient(135deg, rgba(29, 139, 177, 0.62), rgba(49, 99, 172, 0.7));
  box-shadow: 0 0 0 1px rgba(91, 215, 230, 0.18);
}

.toolbar {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
}

.toolbar-btn {
  height: 34px;
  border: 1px solid rgba(122, 164, 213, 0.35);
  border-radius: 8px;
  background: rgba(20, 35, 58, 0.86);
  color: #d6ebff;
  font-size: 13px;
  padding: 0 11px;
  cursor: pointer;
}

.compact-upload {
  padding-inline: 9px;
}

.toolbar-btn.danger {
  border-color: rgba(238, 135, 161, 0.4);
  color: #ffd5e2;
}

.retention-filter {
  width: 104px;
  height: 34px;
  border: 1px solid rgba(122, 164, 213, 0.35);
  border-radius: 8px;
  background: rgba(12, 23, 40, 0.9);
  color: #d6ebff;
  padding: 0 7px;
  font-size: 12px;
}

.cleanup-button {
  border-color: rgba(238, 183, 72, 0.42);
  color: #ffe2a0;
}

.retain-mark {
  width: 24px;
  height: 24px;
  padding: 0;
  border: 0;
  background: transparent;
  color: #657e9b;
  cursor: pointer;
}

.retain-mark.active {
  color: #ffd36d;
  filter: drop-shadow(0 0 5px rgba(255, 196, 75, 0.38));
}

.retain-action.active {
  border-color: rgba(238, 183, 72, 0.62);
  color: #ffe2a0;
}

.hidden-file-input {
  display: none;
}

.toolbar-btn:disabled,
.outline-btn:disabled,
.mini-action:disabled,
.icon-btn:disabled,
.icon-circle:disabled {
  opacity: 0.58;
  cursor: not-allowed;
}

.target-row {
  min-height: 44px;
  padding: 8px 18px;
  border-bottom: 1px solid var(--line);
  display: grid;
  grid-template-columns: auto 240px 1fr;
  gap: 10px;
  align-items: center;
}

.target-row label {
  font-size: 13px;
  color: #a7c3e8;
}

.target-row input,
.target-row select {
  height: 30px;
  border: 1px solid var(--line);
  border-radius: 7px;
  background: rgba(12, 23, 40, 0.9);
  color: #d9ecff;
  padding: 0 8px;
}

.target-row input:focus,
.target-row select:focus {
  outline: none;
  border-color: var(--line-strong);
}

.target-hint {
  font-size: 12px;
  color: #7e9bc3;
}

.table-wrap {
  flex: 1;
  min-height: 0;
  overflow: auto;
}

.category-view {
  flex: 1;
  min-height: 0;
  overflow: auto;
  padding: 14px 16px 24px;
  background:
    radial-gradient(circle at 18% 0%, rgba(34, 131, 159, 0.12), transparent 34%),
    rgba(9, 17, 28, 0.46);
  scroll-behavior: smooth;
}

.category-slider {
  display: grid;
  grid-template-columns: 30px minmax(0, 1fr) 30px;
  align-items: stretch;
  gap: 7px;
  margin-bottom: 14px;
}

.category-slider-arrow {
  border: 1px solid rgba(111, 161, 207, 0.28);
  border-radius: 9px;
  background: rgba(15, 31, 49, 0.88);
  color: #91dbe4;
  font-size: 22px;
  cursor: pointer;
  transition: border-color 0.16s ease, background 0.16s ease, color 0.16s ease;
}

.category-slider-arrow:hover {
  border-color: rgba(88, 205, 224, 0.68);
  background: rgba(23, 52, 72, 0.96);
  color: #d3fbff;
}

.category-overview {
  min-width: 0;
  display: grid;
  grid-auto-flow: column;
  grid-auto-columns: clamp(150px, calc((100% - 36px) / 4.35), 188px);
  gap: 9px;
  overflow-x: auto;
  overflow-y: hidden;
  overscroll-behavior-inline: contain;
  scroll-behavior: smooth;
  scroll-snap-type: x proximity;
  scrollbar-width: none;
}

.category-overview::-webkit-scrollbar {
  display: none;
}

.category-overview-card {
  min-width: 0;
  min-height: 60px;
  display: grid;
  grid-template-columns: 30px minmax(0, 1fr) auto;
  align-items: center;
  gap: 7px;
  padding: 8px;
  border: 1px solid rgba(121, 161, 207, 0.25);
  border-radius: 11px;
  background: linear-gradient(145deg, rgba(22, 38, 59, 0.94), rgba(13, 25, 42, 0.9));
  color: #e7f1fd;
  text-align: left;
  cursor: pointer;
  scroll-snap-align: start;
  transition: transform 0.16s ease, border-color 0.16s ease, background 0.16s ease;
}

.category-overview-card:hover {
  transform: translateY(-1px);
  border-color: rgba(88, 205, 224, 0.62);
  background: linear-gradient(145deg, rgba(25, 52, 76, 0.98), rgba(15, 31, 51, 0.94));
}

.category-overview-card.active {
  border-color: rgba(90, 224, 232, 0.88);
  background: linear-gradient(145deg, rgba(27, 68, 88, 0.98), rgba(16, 38, 59, 0.96));
  box-shadow: inset 0 0 0 1px rgba(92, 226, 235, 0.16), 0 8px 24px rgba(2, 14, 28, 0.26);
}

.category-symbol,
.category-section-title i {
  width: 30px;
  height: 30px;
  display: grid;
  place-items: center;
  border-radius: 9px;
  border: 1px solid rgba(94, 214, 222, 0.4);
  color: #bffaff;
  background: rgba(25, 119, 137, 0.22);
  font-style: normal;
  font-weight: 700;
}

.category-overview-copy {
  min-width: 0;
  display: grid;
  gap: 3px;
}

.category-overview-copy strong { font-size: 13px; }
.category-overview-copy small {
  overflow: hidden;
  color: #839dbd;
  font-size: 10px;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.category-overview-card > b { color: #65d7e9; font-size: 16px; }

.skill-library-panel {
  flex: 1;
  min-height: 0;
  overflow: auto;
  padding: 14px;
}
.skill-library-head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 12px;
  margin-bottom: 12px;
  color: var(--text-main);
}
.skill-library-head strong { display: block; font-size: 15px; }
.skill-library-head span { font-size: 12px; color: var(--text-dim); }
.skill-library-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(240px, 1fr));
  gap: 12px;
}
.skill-library-card {
  display: grid;
  grid-template-columns: 38px minmax(0, 1fr);
  grid-template-rows: auto auto auto;
  gap: 4px 10px;
  padding: 12px;
  border: 1px solid var(--line);
  border-radius: 4px;
  background: rgba(255, 255, 255, 0.55);
  box-shadow: inset 0 1px #fff;
}
.skill-library-icon {
  grid-row: 1 / 4;
  width: 38px;
  height: 38px;
  display: grid;
  place-items: center;
  border-radius: 3px;
  border: 1px solid rgba(47, 102, 135, 0.35);
  color: #2f6687;
  background: rgba(255, 255, 255, 0.5);
  font-weight: 800;
  font-size: 12px;
}
.skill-library-name { font-size: 13px; color: #24313c; overflow-wrap: anywhere; }
.skill-library-desc { margin: 0; font-size: 12px; line-height: 1.5; color: #5d6b74; display: -webkit-box; -webkit-line-clamp: 3; -webkit-box-orient: vertical; overflow: hidden; }
.skill-library-path { font-size: 10px; color: #8a6a2e; overflow-wrap: anywhere; }

.category-groups {
  min-height: 180px;
  border: 1px solid rgba(106, 150, 198, 0.24);
  border-radius: 12px;
  overflow: hidden;
  background: rgba(13, 25, 41, 0.78);
}

.category-section {
  scroll-margin-top: 12px;
  border: 1px solid rgba(106, 150, 198, 0.24);
  border-radius: 12px;
  overflow: hidden;
  background: rgba(13, 25, 41, 0.78);
}

.category-section-head {
  width: 100%;
  min-height: 58px;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  padding: 9px 12px;
  border: 0;
  border-bottom: 1px solid rgba(106, 150, 198, 0.18);
  color: #e7f2ff;
  background: linear-gradient(90deg, rgba(29, 57, 83, 0.72), rgba(15, 29, 47, 0.5));
  cursor: pointer;
}

.category-section-title {
  min-width: 0;
  display: flex;
  align-items: center;
  gap: 10px;
  text-align: left;
}

.category-section-title > span { min-width: 0; display: grid; gap: 2px; }
.category-section-title strong { font-size: 15px; }
.category-section-title small { color: #849fbe; font-size: 11px; }
.category-section-count { display: flex; align-items: center; gap: 10px; color: #8fb0d4; font-size: 12px; }
.category-section-count b { width: 20px; color: #60dae6; font-size: 18px; font-weight: 400; }

.category-file-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 9px;
  padding: 10px;
}

.category-file-card {
  min-width: 0;
  min-height: 150px;
  display: flex;
  flex-direction: column;
  gap: 8px;
  padding: 11px;
  border: 1px solid rgba(102, 147, 196, 0.24);
  border-radius: 10px;
  background: linear-gradient(150deg, rgba(24, 40, 62, 0.9), rgba(13, 24, 40, 0.92));
  cursor: pointer;
  transition: border-color 0.16s ease, transform 0.16s ease;
}

.category-file-card:hover {
  transform: translateY(-1px);
  border-color: rgba(75, 190, 217, 0.58);
}

.category-file-card.selected {
  border-color: rgba(74, 210, 228, 0.9);
  box-shadow: inset 0 0 0 1px rgba(74, 210, 228, 0.18), 0 8px 24px rgba(2, 12, 24, 0.24);
}

.category-file-topline {
  display: flex;
  align-items: center;
  gap: 8px;
}

.category-file-time { margin-left: auto; color: #728da9; font-size: 10px; }
.category-file-name {
  overflow: hidden;
  color: #edf6ff;
  font-size: 15px;
  line-height: 1.3;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.category-file-card > p {
  display: -webkit-box;
  min-height: 38px;
  margin: 0;
  overflow: hidden;
  color: #a9bfd7;
  font-size: 12px;
  line-height: 1.55;
  -webkit-box-orient: vertical;
  -webkit-line-clamp: 2;
}

.category-file-tags {
  display: flex;
  flex-wrap: wrap;
  gap: 5px;
}

.category-file-tags span {
  max-width: 120px;
  overflow: hidden;
  padding: 2px 6px;
  border: 1px solid rgba(101, 160, 214, 0.26);
  border-radius: 999px;
  color: #9fc8e8;
  background: rgba(24, 61, 88, 0.38);
  font-size: 10px;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.category-file-footer {
  min-width: 0;
  margin-top: auto;
  padding-top: 7px;
  border-top: 1px solid rgba(104, 145, 187, 0.14);
  display: flex;
  justify-content: space-between;
  gap: 8px;
  color: #6f8ba8;
  font-size: 10px;
}

.category-file-footer span {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.category-empty {
  min-height: 260px;
  display: grid;
  place-content: center;
  gap: 7px;
  text-align: center;
  color: #7894b3;
}
.category-empty strong { color: #c7d9ea; }

.accent-violet { border-color: rgba(166, 116, 245, 0.48) !important; }
.accent-gold { border-color: rgba(245, 194, 82, 0.62) !important; }
.accent-blue { border-color: rgba(93, 153, 255, 0.48) !important; }
.accent-green { border-color: rgba(74, 201, 143, 0.48) !important; }
.accent-amber { border-color: rgba(238, 183, 72, 0.48) !important; }
.accent-orange { border-color: rgba(239, 131, 69, 0.48) !important; }
.accent-pink { border-color: rgba(235, 104, 166, 0.48) !important; }
.accent-teal { border-color: rgba(56, 201, 188, 0.48) !important; }
.accent-slate { border-color: rgba(138, 153, 174, 0.42) !important; }

.file-table {
  width: 100%;
  min-width: 780px;
  border-collapse: collapse;
}

.file-table th,
.file-table td {
  border-bottom: 1px solid rgba(107, 145, 190, 0.2);
  text-align: left;
  font-size: 13px;
  padding: 11px 10px;
  color: #cee2fb;
}

.file-table th {
  position: sticky;
  top: 0;
  z-index: 2;
  background: #132742;
  color: #8db2df;
  font-size: 12px;
  letter-spacing: 0.03em;
  white-space: nowrap;
}

.file-table td:last-child { white-space: nowrap; }

.file-table tbody tr {
  cursor: pointer;
}

.file-table tbody tr:hover {
  background: rgba(52, 98, 154, 0.18);
}

.file-table tbody tr.selected {
  background: rgba(41, 117, 188, 0.26);
}

.col-selector {
  width: 26px;
}

.col-actions {
  width: 1%;
  white-space: nowrap;
  text-align: right;
}

.row-btn {
  height: 28px;
  margin-left: 6px;
  border: 1px solid rgba(122, 164, 213, 0.35);
  border-radius: 7px;
  background: rgba(20, 35, 58, 0.86);
  color: #d6ebff;
  font-size: 12px;
  padding: 0 9px;
  cursor: pointer;
}

.row-btn:first-child {
  margin-left: 0;
}

.row-btn.primary {
  border-color: transparent;
  background: linear-gradient(135deg, rgba(32, 160, 210, 0.9), rgba(40, 110, 210, 0.92));
  color: #eff8ff;
}

.row-btn.danger {
  border-color: rgba(238, 135, 161, 0.4);
  color: #ffd5e2;
}

.row-btn:disabled {
  opacity: 0.55;
  cursor: not-allowed;
}

.detail-actions {
  display: flex;
  flex-wrap: wrap;
  gap: 7px 0;
  margin-top: 12px;
  padding-top: 11px;
  border-top: 1px solid rgba(122, 164, 213, 0.2);
}

.workspace-modal-backdrop {
  position: fixed;
  inset: 0;
  z-index: 1200;
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 18px;
  background: rgba(4, 10, 18, 0.72);
  backdrop-filter: blur(4px);
}

.workspace-modal {
  width: min(520px, 94vw);
  max-height: min(78vh, 720px);
  display: flex;
  flex-direction: column;
  gap: 10px;
  padding: 16px;
  border-radius: 14px;
  border: 1px solid rgba(120, 180, 220, 0.28);
  background: linear-gradient(180deg, rgba(14, 24, 38, 0.98), rgba(10, 16, 28, 0.98));
  box-shadow: 0 18px 48px rgba(0, 0, 0, 0.45);
}

.workspace-modal-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
}

.workspace-modal-head h3 {
  margin: 0;
  font-size: 18px;
}

.workspace-modal-head p {
  max-width: 620px;
  margin: 5px 0 0;
  color: var(--text-dim);
  font-size: 12px;
}

.cleanup-modal {
  width: min(780px, 94vw);
  max-height: min(82vh, 780px);
}

.cleanup-summary {
  display: flex;
  align-items: center;
  gap: 12px;
  min-height: 34px;
  padding: 5px 8px;
  border: 1px solid rgba(122, 164, 213, 0.2);
  border-radius: 9px;
  color: #a9c6e6;
  font-size: 12px;
}

.cleanup-summary .row-btn {
  margin-left: auto;
}

.cleanup-list {
  min-height: 220px;
  overflow: auto;
  display: grid;
  align-content: start;
  gap: 6px;
}

.cleanup-item {
  display: grid;
  grid-template-columns: 20px 42px minmax(0, 1fr) auto;
  align-items: center;
  gap: 9px;
  padding: 9px 10px;
  border: 1px solid rgba(122, 164, 213, 0.2);
  border-radius: 9px;
  background: rgba(20, 35, 58, 0.62);
}

.cleanup-rank {
  color: #ffd071;
  font-weight: 700;
  text-align: center;
}

.cleanup-copy {
  min-width: 0;
  display: grid;
  gap: 2px;
}

.cleanup-copy strong,
.cleanup-copy small {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.cleanup-copy small { color: #7894b3; }
.cleanup-copy em { color: #9fc0e8; font-size: 11px; font-style: normal; }
.cleanup-meta { color: #7f9bb8; font-size: 11px; text-align: right; white-space: nowrap; }
.cleanup-modal .workspace-modal-actions { align-items: center; justify-content: space-between; color: #7894b3; font-size: 11px; }

.trash-section { margin-top: 12px; padding-top: 12px; border-top: 1px solid rgba(74, 118, 154, 0.28); }
.trash-section-head { display: flex; align-items: center; justify-content: space-between; margin-bottom: 8px; color: #a9bfdc; }
.trash-list { display: grid; gap: 6px; max-height: 180px; overflow: auto; }
.trash-item { display: flex; align-items: center; justify-content: space-between; gap: 12px; padding: 7px 9px; border: 1px solid rgba(74, 118, 154, 0.24); border-radius: 7px; background: rgba(7, 18, 30, 0.44); }
.trash-item > span { display: grid; min-width: 0; }
.trash-item strong, .trash-item small { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.trash-item small, .trash-empty { color: #7894b3; font-size: 11px; }
.trash-empty { margin: 8px 0 0; text-align: center; }

.workspace-modal-meta {
  margin: 0;
  display: grid;
  gap: 2px;
  font-size: 14px;
  color: #e7f2ff;
}

.workspace-modal-meta span {
  font-size: 12px;
  color: var(--text-dim);
}

.workspace-modal-label {
  font-size: 12px;
  color: #9fc0e8;
}

.workspace-modal-search {
  height: 34px;
  border-radius: 8px;
  border: 1px solid rgba(122, 164, 213, 0.35);
  background: rgba(0, 0, 0, 0.28);
  color: inherit;
  padding: 0 10px;
}

.workspace-modal-dirs {
  min-height: 180px;
  max-height: 360px;
  overflow: auto;
  border: 1px solid rgba(122, 164, 213, 0.22);
  border-radius: 10px;
  padding: 6px;
  background: rgba(0, 0, 0, 0.18);
}

.workspace-dir-item {
  display: block;
  width: 100%;
  text-align: left;
  border: 0;
  border-radius: 8px;
  background: transparent;
  color: #d9ebff;
  padding: 8px 10px;
  font-size: 13px;
  cursor: pointer;
}

.workspace-dir-item:hover,
.workspace-dir-item.active {
  background: rgba(52, 120, 188, 0.28);
}

.workspace-modal-actions {
  display: flex;
  justify-content: flex-end;
  gap: 8px;
}

.selector {
  width: 13px;
  height: 13px;
  display: inline-block;
  border-radius: 50%;
  border: 1px solid rgba(123, 177, 238, 0.55);
}

.selector.active {
  border-color: #2ac6ff;
  background: #2ac6ff;
  box-shadow: 0 0 0 2px rgba(45, 199, 255, 0.24);
}

.name-cell {
  display: grid;
  gap: 2px;
}

.name-cell strong {
  font-size: 18px;
  line-height: 1.1;
  color: #ecf5ff;
}

.name-cell span {
  font-size: 12px;
  color: var(--text-dim);
}

.type-badge {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  min-width: 46px;
  padding: 3px 9px;
  border-radius: 999px;
  border: 1px solid transparent;
  font-size: 12px;
  font-weight: 600;
  line-height: 1;
}

.type-badge.type-doc {
  color: #cfdcff;
  background: rgba(102, 128, 235, 0.24);
  border-color: rgba(125, 153, 255, 0.5);
}

.type-badge.type-data {
  color: #b8f8f2;
  background: rgba(36, 142, 163, 0.22);
  border-color: rgba(80, 222, 220, 0.5);
}

.type-badge.type-code {
  color: #e2c7ff;
  background: rgba(120, 66, 177, 0.26);
  border-color: rgba(183, 127, 255, 0.5);
}

.type-badge.type-image {
  color: #ffe0be;
  background: rgba(178, 106, 49, 0.25);
  border-color: rgba(255, 186, 110, 0.5);
}

.type-badge.type-media {
  color: #ffd0dc;
  background: rgba(171, 58, 94, 0.24);
  border-color: rgba(248, 126, 165, 0.5);
}

.type-badge.type-archive {
  color: #f3ddbd;
  background: rgba(158, 116, 56, 0.26);
  border-color: rgba(234, 186, 118, 0.5);
}

.type-badge.type-other {
  color: #d8e7fb;
  background: rgba(68, 101, 139, 0.25);
  border-color: rgba(130, 165, 210, 0.45);
}

.category-pill {
  display: inline-flex;
  align-items: center;
  border: 1px solid rgba(140, 91, 234, 0.5);
  color: #d9c4ff;
  background: rgba(89, 49, 153, 0.38);
  border-radius: 999px;
  font-size: 12px;
  line-height: 1;
  padding: 4px 9px;
  white-space: nowrap;
}

.source-pill {
  display: inline-block;
  max-width: 160px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  padding: 3px 7px;
  border: 1px solid rgba(93, 218, 230, 0.36);
  border-radius: 999px;
  color: #b7f3f6;
  background: rgba(18, 83, 95, 0.34);
  font-size: 11px;
}

.source-muted { color: var(--text-dim); }

.index-state {
  color: #a9bfdc;
}

.index-state.ok {
  color: #44d68f;
}

.index-light {
  width: 9px;
  height: 9px;
  flex: 0 0 auto;
  display: inline-block;
  border: 1px solid rgba(139, 166, 198, 0.52);
  border-radius: 50%;
  background: rgba(82, 101, 125, 0.48);
  box-shadow: inset 0 0 3px rgba(4, 10, 18, 0.8);
}

.index-light.on {
  border-color: rgba(94, 239, 174, 0.9);
  background: #4fe09a;
  box-shadow: 0 0 7px rgba(79, 224, 154, 0.84), 0 0 14px rgba(79, 224, 154, 0.35);
}

.index-light.working { border-color: rgba(93, 210, 255, 0.92); background: #59c9ff; box-shadow: 0 0 7px rgba(89, 201, 255, 0.72); animation: index-pulse 1.2s ease-in-out infinite; }
.index-light.fallback { border-color: rgba(255, 190, 80, 0.95); background: #ffbb4e; box-shadow: 0 0 7px rgba(255, 187, 78, 0.66); }
.index-light.failed { border-color: rgba(255, 95, 109, 0.95); background: #ff5f6d; box-shadow: 0 0 7px rgba(255, 95, 109, 0.64); }
.knowledge-mark {
  min-width: 54px;
  padding: 4px 8px;
  border: 1px solid rgba(91, 126, 166, 0.5);
  border-radius: 4px;
  background: rgba(21, 38, 58, 0.6);
  color: #9eb3ca;
  font-size: 11px;
  line-height: 1;
  cursor: pointer;
}
.knowledge-mark:hover { border-color: rgba(92, 155, 211, 0.82); color: #d5e4f0; }
.knowledge-mark:disabled { cursor: wait; opacity: 0.56; }
.knowledge-mark.active {
  border-color: rgba(181, 137, 51, 0.82);
  background: linear-gradient(135deg, rgba(111, 77, 22, 0.72), rgba(39, 51, 66, 0.82));
  color: #f0d28b;
  box-shadow: inset 0 0 0 1px rgba(244, 217, 151, 0.08);
}
.knowledge-mark.compact { min-width: 48px; padding: 3px 6px; }
@keyframes index-pulse { 50% { opacity: 0.42; } }
.review-card-checkbox { width: 15px; height: 15px; accent-color: #57d9e9; }
.review-approve { border-color: rgba(79, 224, 154, 0.62); color: #72edb1; }
.review-reject { border-color: rgba(255, 95, 109, 0.62); color: #ff8b96; }
.review-reason-input { width: 100%; min-height: 88px; margin-top: 12px; padding: 9px 11px; resize: vertical; border: 1px solid #38516f; border-radius: 8px; background: #0d1826; color: #dce9f7; }

.empty-row {
  text-align: center;
  color: var(--text-dim);
}

.console {
  background: #0d1622;
  display: flex;
  flex-direction: column;
  min-height: 0;
  overflow: hidden;
}

.console-head {
  height: 68px;
  border-bottom: 1px solid var(--line);
  padding: 0 14px;
  display: flex;
  align-items: center;
  justify-content: space-between;
}

.console-head h2 {
  margin: 0;
  color: #eef7ff;
  font-size: 22px;
  letter-spacing: 0;
}

.mode-switch {
  display: flex;
  border: 1px solid var(--line);
  border-radius: 999px;
  overflow: hidden;
}

.mode-switch button {
  border: 0;
  background: transparent;
  color: #89a8d0;
  font-size: 12px;
  padding: 3px 12px;
  cursor: pointer;
}

.mode-switch button.active {
  color: #e7f4ff;
  background: rgba(83, 131, 200, 0.38);
}

.console-block {
  border-bottom: 1px solid var(--line);
  padding: 12px 14px;
}

.console-block:last-of-type {
  flex: 1;
  min-height: 0;
  overflow: auto;
}

.console-block h3 {
  margin: 0 0 9px;
  font-size: 12px;
  letter-spacing: 0.08em;
  color: #88a8cf;
}

.context-list {
  display: grid;
  gap: 8px;
}

.context-item {
  border: 1px solid rgba(109, 153, 208, 0.34);
  border-radius: 8px;
  background: rgba(18, 37, 62, 0.8);
  padding: 9px;
  font-size: 14px;
  color: #d6e9ff;
  word-break: break-all;
}

.detail-grid {
  display: grid;
  gap: 8px;
}

.detail-item {
  border: 1px solid rgba(109, 153, 208, 0.24);
  border-radius: 8px;
  background: rgba(18, 37, 62, 0.64);
  padding: 9px;
  display: grid;
  gap: 4px;
}

.detail-item strong {
  line-height: 1.5;
  word-break: break-word;
}

.category-editor {
  margin-top: 10px;
  display: grid;
  gap: 5px;
  color: #8eaed5;
  font-size: 12px;
}

.category-editor select {
  width: 100%;
  height: 34px;
  border: 1px solid rgba(94, 190, 211, 0.34);
  border-radius: 8px;
  background: rgba(10, 27, 43, 0.94);
  color: #d8eff7;
  padding: 0 9px;
}

.file-summary-card {
  margin-top: 10px;
  padding: 10px;
  border: 1px solid rgba(105, 152, 204, 0.22);
  border-radius: 9px;
  background: rgba(12, 28, 45, 0.76);
}

.file-summary-card > span { color: #8eaed5; font-size: 11px; }
.file-summary-card > p { margin: 7px 0 9px; color: #c5d8ec; font-size: 12px; line-height: 1.6; }

.detail-label {
  font-size: 12px;
  color: #8eaed5;
}

.recommend-card {
  margin-top: 10px;
  border: 1px solid rgba(94, 216, 255, 0.25);
  border-radius: 8px;
  background: rgba(10, 26, 44, 0.86);
  padding: 10px;
}

.recommend-badge {
  display: inline-flex;
  align-items: center;
  padding: 4px 10px;
  border-radius: 999px;
  background: rgba(54, 194, 255, 0.18);
  color: #76dcff;
  font-size: 12px;
  border: 1px solid rgba(54, 194, 255, 0.3);
}

.recommend-card p {
  margin: 10px 0 0;
  font-size: 12px;
  line-height: 1.6;
  color: #cfe1f8;
}

.command-box {
  padding: 12px 14px;
}

.command-box textarea {
  width: 100%;
  min-height: 96px;
  border-radius: 10px;
  border: 1px solid rgba(101, 147, 208, 0.34);
  background: rgba(2, 9, 18, 0.96);
  color: #cde4fb;
  font-family: 'Consolas', 'JetBrains Mono', monospace;
  font-size: 13px;
  line-height: 1.45;
  padding: 10px;
  resize: vertical;
}

.command-box textarea:focus {
  outline: none;
  border-color: var(--line-strong);
}

.command-footer {
  margin-top: 8px;
  display: flex;
  justify-content: space-between;
  align-items: center;
  color: #7e9ac0;
  font-size: 12px;
}

.execute-btn {
  border: 1px solid rgba(87, 193, 243, 0.52);
  border-radius: 8px;
  background: linear-gradient(140deg, rgba(20, 176, 236, 0.92), rgba(37, 148, 247, 0.9));
  color: #082337;
  font-weight: 700;
  height: 34px;
  padding: 0 14px;
  cursor: pointer;
}

.outline-btn {
  height: 34px;
  border: 1px solid rgba(122, 164, 213, 0.35);
  border-radius: 8px;
  background: rgba(20, 35, 58, 0.86);
  color: #d6ebff;
  font-size: 13px;
  padding: 0 11px;
  cursor: pointer;
}

.empty-note {
  margin: 0;
  font-size: 12px;
  color: #7997be;
  padding: 4px 2px;
}

@media (max-width: 1400px) {
  .workspace-grid {
    grid-template-columns: 260px minmax(0, 1fr) 300px;
  }

  .name-cell strong {
    font-size: 15px;
  }

}

@media (max-width: 1120px) {
  .workspace-shell {
    height: auto;
    min-height: 100dvh;
    overflow: visible;
  }

  .workspace-grid {
    height: auto;
    grid-template-columns: 1fr;
  }

  .pipeline,
  .files-area,
  .console {
    border-right: 0;
    border-bottom: 1px solid var(--line);
  }

  .files-head {
    flex-direction: column;
    align-items: flex-start;
    padding: 12px 16px;
  }

  .category-file-grid { grid-template-columns: 1fr; }

  .target-row {
    grid-template-columns: 1fr;
    gap: 6px;
    padding: 10px 16px;
  }

  .search-input {
    width: 220px;
  }
}

@media (max-width: 760px) {
  .topbar {
    height: auto;
    padding: 10px;
    flex-direction: column;
    align-items: flex-start;
    gap: 8px;
  }

  .top-actions {
    width: 100%;
  }

  .search-input {
    width: 100%;
  }

  .files-heading { align-items: flex-start; flex-direction: column; }
  .category-slider { grid-template-columns: 26px minmax(0, 1fr) 26px; gap: 5px; }
  .category-overview { grid-auto-columns: minmax(145px, 72%); }

}

@import "../styles/command/pages/workspace.less";
</style>
