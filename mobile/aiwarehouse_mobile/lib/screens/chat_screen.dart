import 'dart:async';
import 'dart:io';

import 'package:cross_file/cross_file.dart';
import 'package:flutter/material.dart';
import 'package:flutter_tts/flutter_tts.dart';
import 'package:image_picker/image_picker.dart';
import 'package:path_provider/path_provider.dart';
import 'package:record/record.dart';

import '../core/app_strings.dart';
import '../core/app_theme.dart';
import '../models/catalog_models.dart';
import '../services/app_state.dart';
import 'products_screen.dart';

class ChatScreen extends StatefulWidget {
  const ChatScreen({super.key, required this.app});
  final AppState app;
  @override
  State<ChatScreen> createState() => _ChatScreenState();
}

class _ChatScreenState extends State<ChatScreen> {
  final _input = TextEditingController();
  final _scroll = ScrollController();
  final AudioRecorder _recorder = AudioRecorder();
  final ImagePicker _imagePicker = ImagePicker();
  XFile? _attachmentFile;
  String? _barcodeValue;
  final FlutterTts _tts = FlutterTts();
  List<Map<String, dynamic>> _conversations = [];
  List<ChatLine> _messages = [];
  String? _conversationId;
  bool _loading = true;
  bool _sending = false;
  bool _recording = false;
  bool _speaking = false;
  String? _error;

  @override
  void initState() {
    super.initState();
    _configureTts();
    _initialize();
  }

  Future<void> _configureTts() async {
    try {
      await _tts.setSpeechRate(0.48);
      await _tts.setVolume(1);
      if (!mounted) return;
      _tts.setCompletionHandler(() {
        if (mounted) setState(() => _speaking = false);
      });
      _tts.setErrorHandler((_) {
        if (mounted) setState(() => _speaking = false);
      });
    } catch (_) {
      // Voice playback is optional; text chat remains fully usable.
    }
  }

  Future<void> _initialize() async {
    setState(() { _loading = true; _error = null; });
    try {
      _conversations = await widget.app.api.conversations();
      if (!mounted) return;
      if (_conversations.isEmpty) {
        final created = await widget.app.api.createConversation();
        if (!mounted) return;
        _conversations = [created];
      }
      final firstId = _conversations.first['id']?.toString();
      if (firstId != null) await _openConversation(firstId, showLoading: false);
    } catch (error) {
      if (mounted) setState(() => _error = error.toString());
    } finally {
      if (mounted) setState(() => _loading = false);
    }
  }

  Future<void> _openConversation(String id, {bool showLoading = true}) async {
    if (showLoading && mounted) setState(() { _loading = true; _error = null; });
    try {
      final response = await widget.app.api.conversation(id);
      final conversation = response['conversation'] is Map ? Map<String, dynamic>.from(response['conversation'] as Map) : response;
      final rawMessages = conversation['messages'] as List? ?? [];
      if (!mounted) return;
      setState(() {
        _conversationId = id;
        _messages = rawMessages.whereType<Map>().map((e) => ChatLine.fromJson(Map<String, dynamic>.from(e))).toList();
      });
      _scrollToBottom();
    } catch (error) {
      if (mounted) setState(() => _error = error.toString());
    } finally {
      if (showLoading && mounted) setState(() => _loading = false);
    }
  }

  Future<void> _newConversation() async {
    try {
      final created = await widget.app.api.createConversation();
      if (!mounted) return;
      _conversations = [created, ..._conversations];
      await _openConversation('${created['id']}');
    } catch (error) {
      _showMessage(error.toString());
    }
  }

  Future<void> _send({String? overrideText, String? messageId, String? resendMode, String? resendBarcode}) async {
    final draftText = (overrideText ?? _input.text).trim();
    final pendingImage = _attachmentFile;
    final pendingBarcode = _barcodeValue;
    final text = draftText.isNotEmpty
        ? draftText
        : (pendingBarcode != null ? 'Find barcode $pendingBarcode' : (pendingImage != null ? context.strings.t('findThisProduct') : ''));
    if (text.isEmpty || _sending) return;
    var conversationId = _conversationId;
    if (conversationId == null) {
      final created = await widget.app.api.createConversation();
      if (!mounted) return;
      conversationId = '${created['id']}';
      _conversationId = conversationId;
    }
    if (!mounted) return;
    setState(() { _sending = true; _error = null; });
    try {
      final mode = resendMode ?? (pendingImage != null ? 'image' : (pendingBarcode != null ? 'barcode' : 'database'));
      await widget.app.api.sendChat(
        conversationId, text, mode: mode, messageId: messageId,
        barcode: resendBarcode ?? pendingBarcode, imageFile: pendingImage,
      );
      if (!mounted) return;
      if (overrideText == null) _input.clear();
      _attachmentFile = null;
      _barcodeValue = null;
      await _reloadConversations();
      await _openConversation(conversationId, showLoading: false);
    } catch (error) {
      if (mounted) setState(() { _error = error.toString(); if (overrideText == null && _input.text.isEmpty) _input.text = text; });
    } finally {
      if (mounted) setState(() => _sending = false);
    }
  }

  Future<void> _reloadConversations() async {
    _conversations = await widget.app.api.conversations();
  }

  Future<void> _editMessage(ChatLine line) async {
    final controller = TextEditingController(text: line.content);
    final edited = await showDialog<String>(
      context: context,
      builder: (context) => AlertDialog(
        title: Text(context.strings.t('chatEdit')),
        content: TextField(controller: controller, minLines: 2, maxLines: 6, autofocus: true),
        actions: [
          TextButton(onPressed: () => Navigator.pop(context), child: Text(context.strings.t('cancel'))),
          FilledButton(onPressed: () => Navigator.pop(context, controller.text.trim()), child: Text(context.strings.t('save'))),
        ],
      ),
    );
    controller.dispose();
    if (!mounted) return;
    if (edited != null && edited.isNotEmpty) await _send(overrideText: edited, messageId: line.id);
  }

  Future<void> _resend(ChatLine line) => _send(overrideText: line.content, messageId: line.id, resendMode: line.mode, resendBarcode: line.barcode);

  Future<void> _attachImage() async {
    final source = await showModalBottomSheet<ImageSource>(context: context, builder: (context) => SafeArea(child: Wrap(children: [
      ListTile(leading: const Icon(Icons.photo_library_outlined), title: Text(context.strings.t('gallery')), onTap: () => Navigator.pop(context, ImageSource.gallery)),
      ListTile(leading: const Icon(Icons.camera_alt_outlined), title: Text(context.strings.t('camera')), onTap: () => Navigator.pop(context, ImageSource.camera)),
    ])));
    if (!mounted || source == null) return;
    final file = await _imagePicker.pickImage(source: source, imageQuality: 92);
    if (file != null && mounted) setState(() { _attachmentFile = file; _barcodeValue = null; });
  }

  Future<void> _attachBarcode() async {
    final value = await Navigator.of(context).push<String>(MaterialPageRoute(builder: (_) => const BarcodeScannerScreen()));
    if (value != null && mounted) setState(() { _barcodeValue = value; _attachmentFile = null; _input.text = context.strings.t('findBarcode').replaceAll('{value}', value); });
  }

  Future<void> _startRecording() async {
    if (widget.app.user?.canUseDevVoice != true) return;
    try {
      final permitted = await _recorder.hasPermission();
      if (!mounted) return;
      if (!permitted) {
        _showMessage(context.strings.t('microphonePermission'));
        return;
      }
      final directory = await getTemporaryDirectory();
      if (!mounted) return;
      final filePath = '${directory.path}/aiwarehouse-${DateTime.now().millisecondsSinceEpoch}.m4a';
      await _recorder.start(
        const RecordConfig(encoder: AudioEncoder.aacLc, sampleRate: 44100, bitRate: 128000),
        path: filePath,
      );
      if (mounted) setState(() => _recording = true);
    } catch (error) {
      if (mounted) _showMessage(context.strings.t('microphoneError').replaceAll('{error}', '$error'));
    }
  }

  Future<void> _stopRecordingAndRun() async {
    if (!_recording || _sending) return;
    setState(() { _recording = false; _sending = true; _error = null; });
    String? path;
    try {
      path = await _recorder.stop();
      if (!mounted) return;
      if (path == null) throw Exception(context.strings.t('audioEmpty'));
      final fileExists = await File(path).exists();
      if (!mounted) return;
      if (!fileExists) throw Exception(context.strings.t('audioEmpty'));
      final language = widget.app.locale.languageCode;
      final transcriptResult = await widget.app.api.transcribeDevAudio(path, language);
      if (!mounted) return;
      final transcript = '${transcriptResult['text'] ?? ''}'.trim();
      if (transcript.isEmpty) throw Exception(context.strings.t('noSpeech'));
      _input.text = transcript;
      final commandResult = await widget.app.api.sendDevCommand(transcript, language, conversationId: _conversationId);
      if (!mounted) return;
      final conversation = commandResult['conversation'];
      if (conversation is Map && conversation['id'] != null) _conversationId = '${conversation['id']}';
      await _reloadConversations();
      if (!mounted) return;
      if (_conversationId != null) await _openConversation(_conversationId!, showLoading: false);
      if (!mounted) return;
      final assistant = commandResult['assistant_message'];
      final answer = assistant is Map ? '${assistant['content'] ?? ''}' : '';
      if (answer.trim().isNotEmpty) await _speak(answer);
      if (mounted) _input.clear();
    } catch (error) {
      if (mounted) setState(() => _error = error.toString());
    } finally {
      if (path != null) {
        try { await File(path).delete(); } catch (_) { /* Temporary audio cleanup is best effort. */ }
      }
      if (mounted) setState(() => _sending = false);
    }
  }

  Future<void> _speak(String text) async {
    if (!mounted) return;
    try {
      setState(() => _speaking = true);
      await _tts.setLanguage(widget.app.locale.languageCode == 'ar' ? 'ar-EG' : 'en-US');
      if (!mounted) return;
      await _tts.speak(text);
    } catch (error) {
      if (mounted) {
        setState(() => _speaking = false);
        _showMessage(context.strings.t('textToSpeechError').replaceAll('{error}', '$error'));
      }
    }
  }

  Future<void> _stopSpeaking() async {
    await _tts.stop();
    if (mounted) setState(() => _speaking = false);
  }

  void _scrollToBottom() {
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (mounted && _scroll.hasClients) _scroll.animateTo(_scroll.position.maxScrollExtent, duration: const Duration(milliseconds: 280), curve: Curves.easeOutCubic);
    });
  }

  void _showMessage(String message) {
    if (!mounted) return;
    ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text(message)));
  }

  Future<void> _downloadReport(String url, String format) async {
    try {
      await widget.app.api.downloadAndShare(url, fileName: 'aiwarehouse-report.$format');
    } catch (error) {
      _showMessage(error.toString());
    }
  }

  @override
  void dispose() {
    _input.dispose();
    _scroll.dispose();
    unawaited(_recorder.dispose());
    unawaited(_tts.stop().then<void>((_) {}));
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final s = context.strings;
    final palette = AppPalette.forTheme(widget.app.theme);
    final isDev = widget.app.user?.canUseDevVoice == true;
    return Column(
      children: [
        Padding(
          padding: const EdgeInsets.fromLTRB(16, 4, 16, 10),
          child: Row(
            children: [
              Expanded(
                child: PopupMenuButton<String>(
                  onSelected: _openConversation,
                  itemBuilder: (_) => _conversations.map((item) => PopupMenuItem<String>(value: '${item['id']}', child: Text('${item['title'] ?? context.strings.t('conversation')}', maxLines: 1, overflow: TextOverflow.ellipsis))).toList(),
                  child: Row(children: [Icon(Icons.history_rounded, color: palette.primary), const SizedBox(width: 8), Expanded(child: Text(s.t('conversationHistory'), style: TextStyle(color: palette.muted, fontWeight: FontWeight.w600))), const Icon(Icons.expand_more_rounded)]),
                ),
              ),
              IconButton(onPressed: _newConversation, tooltip: s.t('newConversation'), icon: const Icon(Icons.add_comment_outlined)),
            ],
          ),
        ),
        if (_error != null) Padding(padding: const EdgeInsets.symmetric(horizontal: 16, vertical: 4), child: Text(_error!, style: TextStyle(color: palette.danger, fontSize: 12))),
        Expanded(
          child: _loading
              ? const Center(child: CircularProgressIndicator())
              : _messages.isEmpty
                  ? _EmptyChat(app: widget.app)
                  : ListView.builder(
                      controller: _scroll,
                      padding: const EdgeInsets.fromLTRB(14, 6, 14, 16),
                      itemCount: _messages.length,
                      itemBuilder: (context, index) => _MessageBubble(
                        app: widget.app,
                        line: _messages[index],
                        onEdit: isDev || widget.app.user?.role == 'admin' ? () => _editMessage(_messages[index]) : null,
                        onResend: isDev || widget.app.user?.role == 'admin' ? () => _resend(_messages[index]) : null,
                        onDownload: _downloadReport,
                        onSpeak: _speak,
                      ),
                    ),
        ),
        SafeArea(
          top: false,
          child: Container(
            padding: const EdgeInsets.fromLTRB(12, 10, 12, 12),
            decoration: BoxDecoration(color: palette.surface, border: Border(top: BorderSide(color: palette.border))),
            child: Column(children: [
              if (isDev) Row(children: [
                Icon(Icons.verified_user_outlined, color: palette.primary, size: 15),
                const SizedBox(width: 6),
                Expanded(child: Text(s.t('voiceOnlyDev'), style: TextStyle(color: palette.muted, fontSize: 11))),
                if (_speaking) IconButton(onPressed: _stopSpeaking, icon: const Icon(Icons.stop_circle_outlined), tooltip: s.t('stopSpeech')),
                IconButton.filledTonal(
                  onPressed: _sending ? null : (_recording ? _stopRecordingAndRun : _startRecording),
                  icon: Icon(_recording ? Icons.stop_rounded : Icons.mic_none_rounded),
                  tooltip: _recording ? s.t('stopRecording') : s.t('startRecording'),
                ),
              ]),
              if (_attachmentFile != null || _barcodeValue != null)
                Padding(
                  padding: const EdgeInsets.only(bottom: 8),
                  child: Row(children: [
                    Icon(_attachmentFile != null ? Icons.image_outlined : Icons.qr_code_2_rounded, color: palette.primary, size: 18),
                    const SizedBox(width: 8),
                    Expanded(child: Text(_attachmentFile != null ? s.t('productPhotoAttached') : s.t('barcodeLabel').replaceAll('{value}', '$_barcodeValue'), style: TextStyle(color: palette.muted, fontSize: 12))),
                    IconButton(onPressed: () => setState(() { _attachmentFile = null; _barcodeValue = null; }), icon: const Icon(Icons.close_rounded, size: 18)),
                  ]),
                ),
              Row(crossAxisAlignment: CrossAxisAlignment.end, children: [
                IconButton(onPressed: _sending ? null : _attachImage, tooltip: s.t('searchPhoto'), icon: const Icon(Icons.image_outlined)),
                IconButton(onPressed: _sending ? null : _attachBarcode, tooltip: s.t('scanBarcode'), icon: const Icon(Icons.qr_code_scanner_rounded)),
                Expanded(
                  child: TextField(
                    controller: _input,
                    minLines: 1,
                    maxLines: 5,
                    textInputAction: TextInputAction.send,
                    onSubmitted: (_) => _send(),
                    decoration: InputDecoration(hintText: s.t('sendMessage'), contentPadding: const EdgeInsets.symmetric(horizontal: 16, vertical: 13)),
                  ),
                ),
                const SizedBox(width: 8),
                SizedBox(
                  height: 50,
                  width: 50,
                  child: FilledButton(
                    onPressed: _sending ? null : () => _send(),
                    style: FilledButton.styleFrom(padding: EdgeInsets.zero, shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(15))),
                    child: _sending ? const SizedBox(height: 18, width: 18, child: CircularProgressIndicator(strokeWidth: 2, color: Colors.white)) : const Icon(Icons.arrow_upward_rounded),
                  ),
                ),
              ]),
            ]),
          ),
        ),
      ],
    );
  }
}

class _EmptyChat extends StatelessWidget {
  const _EmptyChat({required this.app});
  final AppState app;
  @override
  Widget build(BuildContext context) {
    final palette = AppPalette.forTheme(app.theme);
    return Center(
      child: Padding(
        padding: const EdgeInsets.all(28),
        child: Column(mainAxisAlignment: MainAxisAlignment.center, children: [
          Container(width: 78, height: 78, decoration: BoxDecoration(color: palette.primarySoft, borderRadius: BorderRadius.circular(26)), child: Icon(Icons.auto_awesome_rounded, color: palette.primary, size: 36)),
          const SizedBox(height: 18),
          Text(context.strings.t('noMessages'), textAlign: TextAlign.center, style: Theme.of(context).textTheme.titleMedium?.copyWith(fontWeight: FontWeight.w700)),
          const SizedBox(height: 8),
          Text(context.strings.t('reportHint'), textAlign: TextAlign.center, style: TextStyle(color: palette.muted, fontSize: 12)),
        ]),
      ),
    );
  }
}

class _MessageBubble extends StatelessWidget {
  const _MessageBubble({required this.app, required this.line, required this.onDownload, this.onEdit, this.onResend, this.onSpeak});
  final AppState app;
  final ChatLine line;
  final VoidCallback? onEdit;
  final VoidCallback? onResend;
  final Future<void> Function(String url, String format) onDownload;
  final Future<void> Function(String text)? onSpeak;

  @override
  Widget build(BuildContext context) {
    final userMessage = line.role == 'user';
    final palette = AppPalette.forTheme(app.theme);
    final bubbleColor = userMessage ? palette.primary : palette.surface;
    final textColor = userMessage ? Theme.of(context).colorScheme.onPrimary : palette.text;
    final response = line.response ?? {};
    final downloadMap = response['downloads'] is Map ? Map<String, dynamic>.from(response['downloads'] as Map) : <String, dynamic>{};
    final nestedResult = response['result'] is Map ? Map<String, dynamic>.from(response['result'] as Map) : <String, dynamic>{};
    if (downloadMap.isEmpty && nestedResult['downloads'] is Map) downloadMap.addAll(Map<String, dynamic>.from(nestedResult['downloads'] as Map));

    return Align(
      alignment: userMessage ? AlignmentDirectional.centerEnd : AlignmentDirectional.centerStart,
      child: Container(
        constraints: BoxConstraints(maxWidth: MediaQuery.sizeOf(context).width * .88),
        margin: const EdgeInsets.symmetric(vertical: 6),
        padding: const EdgeInsets.all(13),
        decoration: BoxDecoration(
          color: bubbleColor,
          borderRadius: BorderRadius.only(
            topLeft: const Radius.circular(17), topRight: const Radius.circular(17),
            bottomLeft: Radius.circular(userMessage ? 17 : 5), bottomRight: Radius.circular(userMessage ? 5 : 17),
          ),
          border: userMessage ? null : Border.all(color: palette.border),
        ),
        child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
          Text(line.content, style: TextStyle(color: textColor, height: 1.42)),
          if (!userMessage && downloadMap.isNotEmpty) ...[
            const SizedBox(height: 12),
            Text(context.strings.t('reportFormats'), style: TextStyle(color: textColor, fontWeight: FontWeight.w800, fontSize: 12)),
            const SizedBox(height: 6),
            Wrap(spacing: 6, runSpacing: 6, children: [
              if (downloadMap['pdf'] != null) _DownloadChip(label: 'PDF', icon: Icons.picture_as_pdf_outlined, onTap: () => onDownload('${downloadMap['pdf']}', 'pdf')),
              if (downloadMap['excel'] != null) _DownloadChip(label: 'Excel', icon: Icons.table_chart_outlined, onTap: () => onDownload('${downloadMap['excel']}', 'xlsx')),
              if (downloadMap['chart'] != null) _DownloadChip(label: context.strings.t('chart'), icon: Icons.bar_chart_rounded, onTap: () => onDownload('${downloadMap['chart']}', 'png')),
            ]),
          ],
          if (userMessage && onEdit != null) ...[
            const SizedBox(height: 6),
            Row(mainAxisSize: MainAxisSize.min, children: [
              _MessageAction(icon: Icons.edit_outlined, label: context.strings.t('chatEdit'), onTap: onEdit!, foreground: textColor),
              const SizedBox(width: 6),
              _MessageAction(icon: Icons.refresh_rounded, label: context.strings.t('chatResend'), onTap: onResend ?? () {}, foreground: textColor),
            ]),
          ],
          if (!userMessage && onSpeak != null) Align(
            alignment: AlignmentDirectional.centerEnd,
            child: IconButton(visualDensity: VisualDensity.compact, onPressed: () => onSpeak!(line.content), icon: Icon(Icons.volume_up_outlined, color: palette.muted, size: 18)),
          ),
        ]),
      ),
    );
  }
}

class _DownloadChip extends StatelessWidget {
  const _DownloadChip({required this.label, required this.icon, required this.onTap});
  final String label;
  final IconData icon;
  final VoidCallback onTap;
  @override
  Widget build(BuildContext context) => ActionChip(avatar: Icon(icon, size: 16), label: Text(label), onPressed: onTap);
}

class _MessageAction extends StatelessWidget {
  const _MessageAction({required this.icon, required this.label, required this.onTap, required this.foreground});
  final IconData icon;
  final String label;
  final VoidCallback onTap;
  final Color foreground;
  @override
  Widget build(BuildContext context) => InkWell(
        onTap: onTap,
        borderRadius: BorderRadius.circular(8),
        child: Padding(
          padding: const EdgeInsets.symmetric(horizontal: 7, vertical: 5),
          child: Row(mainAxisSize: MainAxisSize.min, children: [Icon(icon, size: 14, color: foreground.withValues(alpha: .82)), const SizedBox(width: 4), Text(label, style: TextStyle(color: foreground.withValues(alpha: .82), fontSize: 10))]),
        ),
      );
}
