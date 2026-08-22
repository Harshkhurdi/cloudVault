// CloudVault Frontend Single-Page App Logic

document.addEventListener('DOMContentLoaded', () => {
    // State
    let summaryState = {};
    let accountsState = [];
    let filesState = [];

    // DOM Elements
    const statTotalCap = document.getElementById('stat-total-cap');
    const statFreeSpace = document.getElementById('stat-free-space');
    const statUsedText = document.getElementById('stat-used-text');
    const statAccountCount = document.getElementById('stat-account-count');
    const statFileCount = document.getElementById('stat-file-count');
    const poolProgressBar = document.getElementById('pool-progress-bar');
    const accountList = document.getElementById('account-list');
    const accountPoolBadge = document.getElementById('account-pool-badge');
    const fileListBody = document.getElementById('file-list-body');
    const fileSearchInput = document.getElementById('file-search-input');

    // Drag & Drop / File Input
    const dropZone = document.getElementById('drop-zone');
    const fileInput = document.getElementById('file-input');
    const uploadProgress = document.getElementById('upload-progress-container');
    const uploadStatusText = document.getElementById('upload-status-text');

    // Modals
    const modalAddAccount = document.getElementById('modal-add-account');
    const modalChunkMap = document.getElementById('modal-chunk-map');
    const modalRclone = document.getElementById('modal-rclone');

    const btnAddAccount = document.getElementById('btn-add-account');
    const btnExportRclone = document.getElementById('btn-export-rclone');
    const btnCloseAdd = document.getElementById('close-modal-add');
    const btnCancelAdd = document.getElementById('btn-cancel-add');
    const formAddAccount = document.getElementById('form-add-account');

    const btnCloseChunks = document.getElementById('close-modal-chunks');
    const btnCloseChunksFooter = document.getElementById('btn-close-chunks');

    const btnCloseRclone = document.getElementById('close-modal-rclone');
    const btnCloseRcloneFooter = document.getElementById('btn-close-rclone');
    const btnCopyRclone = document.getElementById('btn-copy-rclone');
    const rcloneConfigText = document.getElementById('rclone-config-text');

    // Utility: Format Bytes
    function formatBytes(bytes, decimals = 2) {
        if (!bytes || bytes === 0) return '0.00 B';
        const k = 1024;
        const dm = decimals < 0 ? 0 : decimals;
        const sizes = ['B', 'KB', 'MB', 'GB', 'TB'];
        const i = Math.floor(Math.log(bytes) / Math.log(k));
        return parseFloat((bytes / Math.pow(k, i)).toFixed(dm)) + ' ' + sizes[i];
    }

    // Provider Display Map
    const providerIcons = {
        google_drive: { icon: 'fa-google-drive', class: 'google_drive', name: 'Google Drive' },
        mega: { icon: 'fa-m', class: 'mega', name: 'MEGA' },
        box: { icon: 'fa-box', class: 'box', name: 'Box' },
        pcloud: { icon: 'fa-cloud', class: 'pcloud', name: 'pCloud' },
        onedrive: { icon: 'fa-microsoft', class: 'onedrive', name: 'OneDrive' },
        proton_drive: { icon: 'fa-shield-halved', class: 'proton_drive', name: 'Proton Drive' },
        dropbox: { icon: 'fa-dropbox', class: 'dropbox', name: 'Dropbox' },
        custom_webdav: { icon: 'fa-network-wired', class: 'custom_webdav', name: 'WebDAV' }
    };

    // --- API Calls & Data Fetching ---
    async function loadData() {
        try {
            const [sumRes, accRes, filesRes] = await Promise.all([
                fetch('/api/summary'),
                fetch('/api/accounts'),
                fetch('/api/files')
            ]);

            summaryState = await sumRes.json();
            accountsState = await accRes.json();
            filesState = await filesRes.json();

            renderSummary();
            renderAccounts();
            renderFiles();
        } catch (err) {
            console.error('Failed to load CloudVault data:', err);
        }
    }

    // --- Render Stats ---
    function renderSummary() {
        statTotalCap.textContent = formatBytes(summaryState.total_capacity);
        statFreeSpace.textContent = formatBytes(summaryState.total_free);
        statUsedText.textContent = `${formatBytes(summaryState.total_used)} Used`;
        statAccountCount.textContent = summaryState.account_count;
        statFileCount.textContent = summaryState.file_count;

        const percentage = summaryState.total_capacity > 0 
            ? ((summaryState.total_used / summaryState.total_capacity) * 100).toFixed(1)
            : 0;
        poolProgressBar.style.width = `${percentage}%`;
    }

    // --- Render Account List ---
    function renderAccounts() {
        accountPoolBadge.textContent = `${accountsState.length} Accounts Connected`;
        accountList.innerHTML = '';

        if (accountsState.length === 0) {
            accountList.innerHTML = `<div class="empty-state">No cloud accounts connected. Click "Add Account" to aggregate free storage.</div>`;
            return;
        }

        accountsState.forEach(acc => {
            const info = providerIcons[acc.provider] || { icon: 'fa-cloud', class: 'custom_webdav', name: acc.provider };
            const usedPct = acc.total_bytes > 0 ? ((acc.used_bytes / acc.total_bytes) * 100).toFixed(1) : 0;

            const card = document.createElement('div');
            card.className = 'account-card';
            card.innerHTML = `
                <div class="account-card-top">
                    <div class="account-meta">
                        <div class="provider-badge-icon ${info.class}">
                            <i class="fa-brands ${info.icon}"></i>
                        </div>
                        <div class="acc-title-group">
                            <h4>${acc.name}</h4>
                            <span>${info.name} • ${acc.remote_name || 'no remote'} • ${formatBytes(acc.total_bytes)}</span>
                        </div>
                    </div>
                    <button class="btn-danger-icon" data-id="${acc.id}" title="Delete Account">
                        <i class="fa-solid fa-trash-can"></i>
                    </button>
                </div>
                <div class="progress-bar-bg">
                    <div class="progress-bar-fill" style="width: ${usedPct}%;"></div>
                </div>
                <div style="display: flex; justify-content: space-between; font-size: 11px; color: var(--text-dim);">
                    <span>Used: ${formatBytes(acc.used_bytes)}</span>
                    <span>Free: ${formatBytes(acc.total_bytes - acc.used_bytes)}</span>
                </div>
            `;

            card.querySelector('.btn-danger-icon').addEventListener('click', (e) => {
                e.stopPropagation();
                deleteAccount(acc.id);
            });

            accountList.appendChild(card);
        });
    }

    // --- Render Files ---
    function renderFiles(filterTerm = '') {
        fileListBody.innerHTML = '';
        const filtered = filesState.filter(f => f.filename.toLowerCase().includes(filterTerm.toLowerCase()));

        if (filtered.length === 0) {
            fileListBody.innerHTML = `<tr><td colspan="5" style="text-align: center; color: var(--text-dim); padding: 24px;">No files found in virtual storage pool.</td></tr>`;
            return;
        }

        filtered.forEach(file => {
            const tr = document.createElement('tr');
            const dateStr = new Date(file.created_at * 1000).toLocaleDateString();

            tr.innerHTML = `
                <td>
                    <div class="file-name-cell">
                        <i class="fa-solid fa-file-lines file-type-icon"></i>
                        <span>${file.filename}</span>
                    </div>
                </td>
                <td>${formatBytes(file.file_size)}</td>
                <td>
                    <span class="chunk-badge" data-fileid="${file.id}">
                        <i class="fa-solid fa-cubes"></i> ${file.total_chunks} Chunks
                    </span>
                </td>
                <td style="color: var(--text-dim);">${dateStr}</td>
                <td>
                    <div style="display: flex; gap: 8px;">
                        <button class="btn btn-secondary btn-sm btn-download" data-fileid="${file.id}">
                            <i class="fa-solid fa-download"></i>
                        </button>
                        <button class="btn-danger-icon btn-delete-file" data-fileid="${file.id}">
                            <i class="fa-solid fa-trash"></i>
                        </button>
                    </div>
                </td>
            `;

            // Chunk Visualizer click
            tr.querySelector('.chunk-badge').addEventListener('click', () => openChunkModal(file));
            
            // Download click
            tr.querySelector('.btn-download').addEventListener('click', () => downloadFile(file.id));

            // Delete click
            tr.querySelector('.btn-delete-file').addEventListener('click', () => deleteFile(file.id));

            fileListBody.appendChild(tr);
        });
    }

    // Search filter
    fileSearchInput.addEventListener('input', (e) => {
        renderFiles(e.target.value);
    });

    // --- File Upload Logic ---
    async function uploadFile(fileObj) {
        uploadProgress.classList.remove('hidden');
        uploadStatusText.textContent = `Uploading & auto-splitting ${fileObj.name}...`;

        const formData = new FormData();
        formData.append('file', fileObj);

        try {
            const res = await fetch('/api/upload', {
                method: 'POST',
                body: formData
            });
            const data = await res.json();
            if (data.success) {
                await loadData();
            } else {
                alert('Upload Error: ' + (data.error || 'Failed to upload file'));
            }
        } catch (err) {
            alert('Upload error: ' + err.message);
        } finally {
            uploadProgress.classList.add('hidden');
            fileInput.value = '';
        }
    }

    // Drag & Drop Listeners
    ['dragenter', 'dragover'].forEach(eventName => {
        dropZone.addEventListener(eventName, (e) => {
            e.preventDefault();
            e.stopPropagation();
            dropZone.classList.add('dragover');
        }, false);
    });

    ['dragleave', 'drop'].forEach(eventName => {
        dropZone.addEventListener(eventName, (e) => {
            e.preventDefault();
            e.stopPropagation();
            dropZone.classList.remove('dragover');
        }, false);
    });

    dropZone.addEventListener('drop', (e) => {
        const files = e.dataTransfer.files;
        if (files.length > 0) {
            uploadFile(files[0]);
        }
    });

    fileInput.addEventListener('change', (e) => {
        if (fileInput.files.length > 0) {
            uploadFile(fileInput.files[0]);
        }
    });

    // --- Download File ---
    function downloadFile(fileId) {
        window.location.href = `/api/download/${fileId}`;
    }

    // --- Delete File ---
    async function deleteFile(fileId) {
        if (!confirm('Are you sure you want to delete this file from all cloud accounts?')) return;
        try {
            await fetch(`/api/files/${fileId}`, { method: 'DELETE' });
            await loadData();
        } catch (err) {
            alert('Failed to delete file: ' + err.message);
        }
    }

    // --- Delete Account ---
    async function deleteAccount(accId) {
        if (!confirm('Are you sure you want to delete this account from your pool?')) return;
        try {
            await fetch(`/api/accounts/${accId}`, { method: 'DELETE' });
            await loadData();
        } catch (err) {
            alert('Failed to delete account: ' + err.message);
        }
    }

    // --- Modal Handlers ---
    // Add Account Modal
    async function loadRemotesDropdown() {
        const accRemote = document.getElementById('acc-remote');
        try {
            const res = await fetch('/api/remotes');
            const data = await res.json();
            accRemote.innerHTML = '';
            if (!data.remotes || data.remotes.length === 0) {
                accRemote.innerHTML = '<option value="">No rclone remotes found — run `rclone config` first</option>';
                return;
            }
            data.remotes.forEach(r => {
                const opt = document.createElement('option');
                opt.value = r;
                opt.textContent = r;
                accRemote.appendChild(opt);
            });
        } catch (err) {
            accRemote.innerHTML = '<option value="">Failed to load remotes</option>';
        }
    }

    btnAddAccount.addEventListener('click', () => {
        loadRemotesDropdown();
        modalAddAccount.classList.remove('hidden');
    });
    [btnCloseAdd, btnCancelAdd].forEach(btn => btn.addEventListener('click', () => modalAddAccount.classList.add('hidden')));

    formAddAccount.addEventListener('submit', async (e) => {
        e.preventDefault();
        const name = document.getElementById('acc-name').value;
        const provider = document.getElementById('acc-provider').value;
        const remote_name = document.getElementById('acc-remote').value;
        const gb = document.getElementById('acc-gb').value;

        try {
            const res = await fetch('/api/accounts', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ name, provider, remote_name, gb })
            });
            const data = await res.json();
            if (data.success) {
                modalAddAccount.classList.add('hidden');
                formAddAccount.reset();
                await loadData();
            } else {
                alert('Error: ' + data.error);
            }
        } catch (err) {
            alert('Failed to add account: ' + err.message);
        }
    });

    // Chunk Map Modal
    function openChunkModal(file) {
        document.getElementById('chunk-modal-title').innerHTML = `<i class="fa-solid fa-sitemap"></i> ${file.filename} - Chunk Distribution`;
        document.getElementById('chunk-file-info').innerHTML = `
            <strong>Size:</strong> ${formatBytes(file.file_size)} | 
            <strong>Total Chunks:</strong> ${file.total_chunks} | 
            <strong>SHA256:</strong> <span style="font-family: monospace; font-size: 11px;">${file.sha256.substring(0, 16)}...</span>
        `;

        const grid = document.getElementById('chunk-cards-grid');
        grid.innerHTML = '';

        file.chunks.forEach(c => {
            const info = providerIcons[c.provider] || { name: c.provider };
            const card = document.createElement('div');
            card.className = 'chunk-card';
            card.innerHTML = `
                <span class="chunk-card-idx">Chunk #${c.chunk_index}</span>
                <span class="chunk-card-prov"><i class="fa-solid fa-cloud"></i> ${c.account_name} (${info.name})</span>
                <span style="font-size: 11px; color: var(--text-muted);">${formatBytes(c.chunk_size)}</span>
                <span class="chunk-card-hash">Hash: ${c.sha256.substring(0, 12)}...</span>
            `;
            grid.appendChild(card);
        });

        modalChunkMap.classList.remove('hidden');
    }

    [btnCloseChunks, btnCloseChunksFooter].forEach(btn => btn.addEventListener('click', () => modalChunkMap.classList.add('hidden')));

    // Rclone Modal
    btnExportRclone.addEventListener('click', async () => {
        try {
            const res = await fetch('/api/rclone');
            const data = await res.json();
            rcloneConfigText.value = data.rclone_config;
            modalRclone.classList.remove('hidden');
        } catch (err) {
            alert('Failed to generate rclone config: ' + err.message);
        }
    });

    [btnCloseRclone, btnCloseRcloneFooter].forEach(btn => btn.addEventListener('click', () => modalRclone.classList.add('hidden')));

    btnCopyRclone.addEventListener('click', () => {
        rcloneConfigText.select();
        document.execCommand('copy');
        alert('✓ rclone.conf copied to clipboard!');
    });

    // Initial load
    loadData();
});
