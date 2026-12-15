"""
Chat API Views with RAG Integration & Travel Chatbot
=====================================================
Sử dụng RAG Agent với Vector Database và Travel Chatbot với LLM
"""

import os
import sys
from secrets import token_urlsafe
from pathlib import Path
from rest_framework.views import APIView
from rest_framework.response import Response
from rest_framework import serializers, status
from rest_framework.permissions import AllowAny
from rest_framework.authentication import SessionAuthentication
from rest_framework_simplejwt.authentication import JWTAuthentication
from django.conf import settings
from django.core.cache import cache
from django.db.models import Q
import logging

# Add backend directory to path for agents, tools, ml, etc.
# BASE_DIR (vivu_backend) is already added in settings.py, but adding here for safety
BACKEND_DIR = Path(__file__).resolve().parent.parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

# Django imports
from apps.places.models import DiaDiem, TinhThanh
from apps.itineraries.models import LichTrinh

logger = logging.getLogger(__name__)

CHAT_HISTORY_TTL_SECONDS = 60 * 60 * 6
CHAT_HISTORY_MAX_MESSAGES = 20


class ChatRequestSerializer(serializers.Serializer):
    message = serializers.CharField(max_length=4000)
    destination = serializers.CharField(max_length=200, allow_blank=True, allow_null=True, required=False)
    conversation_id = serializers.RegexField(
        r"\A[A-Za-z0-9_-]*\Z", max_length=80, allow_blank=True, allow_null=True, required=False,
    )
    use_chatbot = serializers.BooleanField(default=True)
    trip_id = serializers.IntegerField(min_value=1, required=False)


class ItineraryChatRequestSerializer(serializers.Serializer):
    destination = serializers.CharField(max_length=200)
    days = serializers.IntegerField(min_value=1, max_value=30, default=3)
    travelers = serializers.IntegerField(min_value=1, max_value=50, default=2)
    travel_style = serializers.CharField(max_length=100, default='standard')
    interests = serializers.ListField(
        child=serializers.CharField(max_length=100), max_length=20, required=False,
    )


def _scoped_conversation_id(request, conversation_id):
    if not conversation_id:
        return ''
    if request.user.is_authenticated:
        return f"user:{request.user.pk}:{conversation_id}"
    session = getattr(request, 'session', None)
    if session is None:
        return ''
    if 'chat_scope' not in session:
        session['chat_scope'] = token_urlsafe(24)
    return f"guest:{session['chat_scope']}:{conversation_id}"


def _conversation_cache_key(conversation_id: str) -> str:
    return f"travel_chat:v2:conversation:{conversation_id}"


def _load_conversation_history(conversation_id: str) -> list:
    if not conversation_id:
        return []
    return cache.get(_conversation_cache_key(conversation_id), [])


def _save_conversation_history(conversation_id: str, history: list) -> None:
    if not conversation_id:
        return
    cache.set(_conversation_cache_key(conversation_id), history[-CHAT_HISTORY_MAX_MESSAGES:], CHAT_HISTORY_TTL_SECONDS)


def _record_conversation_turn(conversation_id: str, role: str, content: str) -> list:
    history = _load_conversation_history(conversation_id)
    history.append({'role': role, 'content': content})
    _save_conversation_history(conversation_id, history)
    return history


class ChatView(APIView):
    """
    RAG Chat API với Travel Chatbot - Sử dụng Vector Database và LLM để trả lời câu hỏi
    
    POST /api/v1/chat/
    {
        "message": "Khách sạn nào tốt ở Hà Nội?",
        "destination": "Hà Nội",  # Optional
        "conversation_id": "optional-conversation-id",
        "use_chatbot": true  # Sử dụng Travel Chatbot (default: true)
    }
    """
    permission_classes = [AllowAny]
    authentication_classes = [JWTAuthentication, SessionAuthentication]
    serializer_class = ChatRequestSerializer
    
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.rag_agent = None
        self.travel_chatbot = None
        self._initialize_agents()
    
    def _initialize_agents(self):
        """Khởi tạo RAG Agent và Travel Chatbot"""
        # Initialize RAG Agent
        try:
            from agents.travel_agents.rag import RAGAgent
            self.rag_agent = RAGAgent()
            logger.info("RAG Agent initialized successfully")
        except Exception as e:
            logger.warning(f"RAG Agent initialization failed: {e}")
            self.rag_agent = None
        
        # Initialize Travel Chatbot
        try:
            from ml.travel_chatbot import get_travel_chatbot
            self.travel_chatbot = get_travel_chatbot(llm_provider='openai')
            logger.info("Travel Chatbot initialized successfully")
        except Exception as e:
            logger.warning(f"Travel Chatbot initialization failed: {e}")
            self.travel_chatbot = None
    
    def _search_places_from_db(self, query: str, destination: str = None, limit: int = 10) -> list:
        """Tìm kiếm địa điểm từ HybridSearchService (BM25 + Vector + RRF + Rerank) với ID xác thực từ DB."""
        try:
            from services.assistant_grounding import (
                extract_query_constraints,
                retrieve_grounded_candidates,
            )

            constraints = extract_query_constraints(query, destination)
            return retrieve_grounded_candidates(query, constraints, limit=limit)
        except Exception as e:
            logger.error(f"Error searching places via HybridSearchService: {e}", exc_info=True)
            return []
    
    def _get_context_from_multiple_sources(self, message: str, destination: str = None) -> str:
        """Lấy context từ nhiều nguồn: Database, Vector DB, Web search"""
        context_parts = []
        
        # 1. Hybrid Search (BM25 + Dense Vector + RRF + Rerank) với place_id xác thực
        try:
            hybrid_places = self._search_places_from_db(message, destination, limit=5)
            if hybrid_places:
                context_parts.append("=== Địa điểm đề xuất (Hybrid RAG, ID đã xác thực) ===")
                for place in hybrid_places:
                    context_parts.append(
                        f"- [ID:{place['place_id']}] {place['name']} ({place['city']}, {place['category']}): "
                        f"{place['description'][:150] if place['description'] else 'Không có mô tả'}. "
                        f"Đánh giá: {place['rating']}/5 ({place.get('match_reason', '')})"
                    )
        except Exception as e:
            logger.error(f"Error getting Hybrid RAG context: {e}")
        
        # 2. Search từ Vector DB (semantic search)
        try:
            if self.rag_agent and hasattr(self.rag_agent, 'vector_db') and self.rag_agent.vector_db:
                vector_results = self.rag_agent.vector_db.semantic_search(
                    query=message,
                    n_results=5,
                    city_filter=destination
                )
                if vector_results:
                    context_parts.append("\n=== Địa điểm từ Vector DB (Semantic Search) ===")
                    for place in vector_results[:5]:
                        name = place.get('name', '')
                        desc = place.get('description', '')
                        city = place.get('city', '')
                        if name:
                            context_parts.append(f"- {name} ({city}): {desc[:150] if desc else 'Không có mô tả'}")
        except Exception as e:
            logger.error(f"Error getting Vector DB context: {e}")
        
        # 3. Search từ Travel Chatbot Vector DB nếu có
        try:
            if self.travel_chatbot and self.travel_chatbot.vector_db:
                vector_context = self.travel_chatbot._get_context_from_vector_db(
                    f"{message} {destination}" if destination else message,
                    n_results=5
                )
                if vector_context:
                    context_parts.append("\n=== Thông tin bổ sung ===")
                    context_parts.append(vector_context)
        except Exception as e:
            logger.error(f"Error getting Travel Chatbot context: {e}")
        
        return "\n".join(context_parts)
    
    def post(self, request):
        """Xử lý câu hỏi từ user với workflow tìm kiếm thông tin"""
        import math
        import time
        from apps.analytics.telemetry import record_ai_operation

        started = time.perf_counter()
        serializer = ChatRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        message = data['message']
        destination = data.get('destination')
        conversation_id = data.get('conversation_id') or ''
        history_id = _scoped_conversation_id(request, conversation_id)
        use_chatbot = data['use_chatbot']

        def _emit_chat_telemetry(
            *,
            reply_text: str,
            sources_list: list,
            source_tag: str,
            op_status: str = 'success',
            err_type: str = '',
            err_msg: str = '',
            tool_calls: int = 1,
            tool_ok: int = 1,
            grounding_rate_override=None,
            search_source: str = 'internal_fallback',
        ) -> None:
            p_tok = math.ceil(len(message.encode('utf-8')) / 4) if message else 0
            c_tok = math.ceil(len((reply_text or '').encode('utf-8')) / 4) if reply_text else 0
            grounding_rate = grounding_rate_override
            model_name = 'local_hybrid_rag'
            provider = 'local_hybrid'
            if self.travel_chatbot and getattr(self.travel_chatbot, 'llm', None) and source_tag == 'travel_chatbot_with_search':
                provider = str(getattr(self.travel_chatbot, 'llm_provider', 'llm') or 'llm')
                model_name = str(getattr(self.travel_chatbot, 'model_name', '') or provider)
            elif source_tag == 'rag_agent':
                provider = 'rag_agent'
                model_name = 'bm25+chromadb-minilm'
            record_ai_operation(
                module='assistant',
                endpoint='/api/v1/chat/',
                operation_name='vivu_ai_chat',
                provider=provider,
                model_name=model_name,
                retrieval_mode='hybrid_rerank',
                latency_ms=(time.perf_counter() - started) * 1000.0,
                prompt_tokens=p_tok,
                completion_tokens=c_tok,
                tool_calls_count=tool_calls,
                tool_success_count=tool_ok,
                poi_grounding_rate=grounding_rate,
                status=op_status,
                error_type=err_type,
                error_message=err_msg,
                trace_metadata={
                    'source_tag': source_tag,
                    'destination': destination or '',
                    'sources_count': len(sources_list or []),
                    'search_source': search_source,
                },
            )

        from config.langsmith_config import get_langsmith_config

        with get_langsmith_config().tracing_scope(
            tags=['assistant', 'chat'],
            metadata={'destination': destination or ''},
            thread_id=conversation_id or history_id,
        ):
            return self._execute_chat_post(
                request=request,
                message=message,
                destination=destination,
                conversation_id=conversation_id,
                history_id=history_id,
                use_chatbot=use_chatbot,
                data=data,
                _emit_chat_telemetry=_emit_chat_telemetry,
            )

    def _execute_chat_post(
        self,
        *,
        request,
        message: str,
        destination,
        conversation_id: str,
        history_id: str,
        use_chatbot: bool,
        data: dict,
        _emit_chat_telemetry,
    ):
        try:
            user_id = request.user.id if request.user.is_authenticated else 0
            cache_key = f"chat_rate_limit:user_{user_id}"
            count = cache.get(cache_key, 0)
            if count >= 30:
                return Response({
                    'error': 'Quá nhiều yêu cầu. Vui lòng thử lại sau.'
                }, status=status.HTTP_429_TOO_MANY_REQUESTS)
            cache.set(cache_key, count + 1, 60)
            conversation_history = _load_conversation_history(history_id)
            recent_history = conversation_history[-10:]

            from services.assistant_grounding import (
                build_zero_result_response,
                extract_query_constraints,
                hydrate_places_from_sqlite,
                parse_and_verify_llm_output,
                run_llm_with_timeout,
            )

            logger.info(f"Searching information for query: {message}, destination: {destination}")
            constraints = extract_query_constraints(message, destination)
            candidates = self._search_places_from_db(message, destination, limit=8)

            web_results = []
            try:
                from services.tavily_grounding import search_tavily_web, should_trigger_tavily_web_search

                should_web, _web_reason = should_trigger_tavily_web_search(message, len(candidates))
                if should_web:
                    web_results = search_tavily_web(
                        message,
                        destination=destination or constraints.destination or constraints.province or '',
                        module='assistant',
                        endpoint='/api/v1/chat/',
                        timeout_seconds=4.0,
                        max_results=4,
                    )
            except Exception as web_exc:
                logger.debug("Tavily web grounding skipped in ChatView: %s", web_exc)

            def _attach_web_citations(text: str) -> str:
                if not web_results:
                    return text
                citations = " | ".join(
                    f"{item['title']} ({item['citation_url']})"
                    for item in web_results[:2]
                    if item.get('citation_url')
                )
                return f"{text} Nguồn tham khảo web: {citations}." if citations else text

            # Zero-Result Short-Circuit Guardrail: do not invoke LLM when 0 active POIs match
            if not candidates and not web_results:
                zero_reply = build_zero_result_response(message, constraints)
                _record_conversation_turn(history_id, 'user', message)
                updated_history = _record_conversation_turn(history_id, 'assistant', zero_reply)
                _emit_chat_telemetry(
                    reply_text=zero_reply,
                    sources_list=[],
                    source_tag='zero_result_guardrail',
                    op_status='success',
                    tool_calls=1,
                    tool_ok=1,
                )
                return Response({
                    'status': 'success',
                    'message': zero_reply,
                    'sources': [],
                    'source': 'zero_result_guardrail',
                    'destination': constraints.destination or constraints.province or destination,
                    'conversation_id': conversation_id,
                    'conversation_turns': len(updated_history),
                }, status=status.HTTP_200_OK)

            candidate_ids = {int(c['place_id']) for c in candidates if c.get('place_id') is not None}
            default_candidate_ids = [int(c['place_id']) for c in candidates if c.get('place_id') is not None]
            candidate_meta = {int(c['place_id']): c for c in candidates if c.get('place_id') is not None}

            context = "\n".join(
                f"[ID:{p['place_id']}] {p['name']} · {p.get('address', '')} · {p.get('price', 0)} VND"
                for p in candidates
            )
            if data.get('trip_id') and request.user.is_authenticated:
                trip = LichTrinh.objects.filter(pk=data['trip_id'], maNguoiDung=request.user).first()
                if trip:
                    context += (
                        f"\nChuyến đi của người dùng: {trip.tieuDe} "
                        f"({trip.ngayBatDau} đến {trip.ngayKetThuc}), ngân sách {trip.nganSach}.\n"
                        f"Chi tiết đã lưu: {trip.chiTiet[:4000]}"
                    )

            grounding_instruction = (
                "\n\n[QUY TẮC BẮT BUỘC]: Chỉ được chọn địa điểm từ danh sách [ID:...] ở trên. "
                "Viết reply_text ngắn gọn 2-3 câu giải thích vì sao các lựa chọn phù hợp nhu cầu và lưu ý giá/giờ mở cửa lấy từ dữ liệu mở chưa kiểm chứng trực tiếp; "
                "KHÔNG liệt kê danh sách đánh số hay lặp lại tên, địa chỉ, giá vì thẻ địa điểm sẽ hiển thị ngay bên dưới. "
                "Trả về JSON hợp lệ theo dạng {\"reply_text\": \"...\", \"selected_place_ids\": [ID1, ID2]}."
            )
            llm_failure_type = ''
            llm_failure_msg = ''
            rejected_grounding_rate = None

            if use_chatbot and self.travel_chatbot and self.travel_chatbot.llm:
                try:
                    enhanced_message = message
                    if context:
                        enhanced_message = f"{message}\n\nThông tin tìm được:\n{context}{grounding_instruction}"

                    if recent_history:
                        history_prompt = "\n".join(
                            f"{item.get('role', 'user')}: {item.get('content', '')}"
                            for item in recent_history
                        )
                        enhanced_message = (
                            f"Lịch sử hội thoại gần đây:\n{history_prompt}\n\n"
                            f"Câu hỏi mới: {enhanced_message}"
                        )

                    chatbot_response = run_llm_with_timeout(
                        self.travel_chatbot.chat,
                        user_message=enhanced_message,
                        use_rag=False,
                        destination=destination,
                        timeout_seconds=settings.ASSISTANT_LLM_TIMEOUT_SECONDS,
                    )

                    if isinstance(chatbot_response, dict) and 'error' not in chatbot_response:
                        parsed = parse_and_verify_llm_output(
                            chatbot_response,
                            candidate_ids=candidate_ids,
                        )
                        if parsed['ok']:
                            sources = hydrate_places_from_sqlite(parsed['verified_ids'], candidate_meta)
                            _record_conversation_turn(history_id, 'user', message)
                            reply_text = _attach_web_citations(
                                self._format_response_from_places(message, sources)
                                if parsed['proposed_ids'] else parsed['reply_text']
                            )
                            updated_history = _record_conversation_turn(
                                history_id,
                                'assistant',
                                reply_text,
                            )
                            _emit_chat_telemetry(
                                reply_text=reply_text,
                                sources_list=sources,
                                source_tag='travel_chatbot_with_search',
                                op_status='success',
                                tool_calls=2,
                                tool_ok=2 if sources else 1,
                                grounding_rate_override=parsed['grounding_rate'],
                                search_source=web_results[0].get('search_source', 'tavily') if web_results else 'internal_fallback',
                            )
                            return Response({
                                'status': 'success',
                                'message': reply_text,
                                'context_used': bool(context),
                                'destination': destination or chatbot_response.get('destination'),
                                'sources': sources,
                                'web_results': web_results,
                                'source': 'travel_chatbot_with_search',
                                'conversation_id': conversation_id,
                                'conversation_turns': len(updated_history),
                            }, status=status.HTTP_200_OK)
                        rejected_grounding_rate = parsed['grounding_rate']
                        llm_failure_type = 'MalformedLLMResponse'
                        llm_failure_msg = parsed.get('error') or 'Malformed JSON from travel_chatbot'
                        logger.warning(f"Travel Chatbot returned malformed output: {llm_failure_msg}")
                    else:
                        llm_failure_type = 'LLMErrorResponse'
                        llm_failure_msg = str((chatbot_response or {}).get('error', 'Unknown chatbot error'))
                except Exception as e:
                    llm_failure_type = type(e).__name__
                    llm_failure_msg = str(e)
                    logger.error(f"Error in Travel Chatbot with search: {e}", exc_info=True)

            if self.rag_agent and not llm_failure_type:
                try:
                    from agents.travel_agents.rag import Doc

                    docs = [
                        Doc(content=f"[ID:{p['place_id']}] {p['name']} · {p.get('address', '')}", metadata=p)
                        for p in candidates
                    ]
                    raw_rag_reply = run_llm_with_timeout(
                        self.rag_agent.generate,
                        query=message + grounding_instruction,
                        context_docs=docs,
                        conversation_history=[],
                        timeout_seconds=settings.ASSISTANT_LLM_TIMEOUT_SECONDS,
                    )
                    parsed_rag = parse_and_verify_llm_output(
                        raw_rag_reply, candidate_ids=candidate_ids,
                    )
                    if parsed_rag['ok']:
                        rag_sources = hydrate_places_from_sqlite(parsed_rag['verified_ids'], candidate_meta)
                        response_text = _attach_web_citations(
                            self._format_response_from_places(message, rag_sources)
                            if parsed_rag['proposed_ids'] else parsed_rag['reply_text']
                        )
                        response_data = {
                            'status': 'success',
                            'message': response_text,
                            'sources': rag_sources,
                            'web_results': web_results,
                            'source': 'rag_agent',
                            'conversation_id': conversation_id,
                        }
                        _record_conversation_turn(history_id, 'user', message)
                        updated_history = _record_conversation_turn(history_id, 'assistant', response_text)
                        response_data['conversation_turns'] = len(updated_history)
                        _emit_chat_telemetry(
                            reply_text=response_text,
                            sources_list=rag_sources,
                            source_tag='rag_agent',
                            op_status='success',
                            err_type=llm_failure_type,
                            err_msg=llm_failure_msg,
                            tool_calls=1,
                            tool_ok=1 if rag_sources else 0,
                            grounding_rate_override=parsed_rag['grounding_rate'],
                        )
                        return Response(response_data, status=status.HTTP_200_OK)
                    rejected_grounding_rate = parsed_rag['grounding_rate']
                    llm_failure_type = 'MalformedLLMResponse'
                    llm_failure_msg = parsed_rag.get('error') or 'Malformed JSON from rag_agent'
                    logger.warning(f"RAG Agent returned malformed output: {llm_failure_msg}")

                except Exception as e:
                    llm_failure_type = type(e).__name__
                    llm_failure_msg = str(e)
                    logger.error(f"Error in RAG chat: {e}", exc_info=True)

            db_places = candidates[:5]
            if db_places:
                sources = hydrate_places_from_sqlite(default_candidate_ids[:3], candidate_meta)
                response_text = _attach_web_citations(self._format_response_from_places(message, sources or db_places))
                _record_conversation_turn(history_id, 'user', message)
                turns = len(
                    _record_conversation_turn(
                        history_id,
                        'assistant',
                        response_text,
                    )
                )
                _emit_chat_telemetry(
                    reply_text=response_text,
                    sources_list=sources,
                    source_tag='database_search',
                    op_status='fallback',
                    err_type=llm_failure_type,
                    err_msg=llm_failure_msg,
                    tool_calls=1,
                    tool_ok=1,
                    grounding_rate_override=rejected_grounding_rate,
                )
                return Response({
                    'status': 'success',
                    'message': response_text,
                    'sources': sources,
                    'web_results': web_results,
                    'source': 'database_search',
                    'conversation_id': conversation_id,
                    'conversation_turns': turns,
                }, status=status.HTTP_200_OK)

            fallback_message = _attach_web_citations(self._fallback_response(message))
            _record_conversation_turn(history_id, 'user', message)
            updated_history = _record_conversation_turn(history_id, 'assistant', fallback_message)
            _emit_chat_telemetry(
                reply_text=fallback_message,
                sources_list=[],
                source_tag='web_search' if web_results else 'fallback',
                op_status='success' if web_results else 'fallback',
                tool_calls=1,
                tool_ok=1 if web_results else 0,
            )
            return Response({
                'status': 'success',
                'message': fallback_message,
                'sources': [],
                'web_results': web_results,
                'source': 'web_search' if web_results else 'fallback',
                'conversation_id': conversation_id,
                'conversation_turns': len(updated_history),
                'note': 'Thông tin tham khảo từ web.' if web_results else 'Không tìm thấy thông tin. Vui lòng kiểm tra API keys hoặc thử lại với câu hỏi khác.'
            }, status=status.HTTP_200_OK)

        except Exception as e:
            logger.error(f"Error in chat API: {e}", exc_info=True)
            _emit_chat_telemetry(
                reply_text='',
                sources_list=[],
                source_tag='exception',
                op_status='error',
                err_type=type(e).__name__,
                err_msg=str(e),
                tool_calls=1,
                tool_ok=0,
            )
            return Response({
                'error': 'Có lỗi xảy ra khi xử lý tin nhắn'
            }, status=status.HTTP_500_INTERNAL_SERVER_ERROR)

    def _format_response_from_places(self, query: str, places: list) -> str:
        """Format concise Vietnamese summary when hydrated cards are rendered below."""
        if not places:
            return self._fallback_response(query)

        top_places = places[:3]
        names = ", ".join(place["name"] for place in top_places if place.get("name"))
        cities = sorted({place.get("city") for place in top_places if place.get("city")})
        area_note = f" tại {', '.join(cities)}" if cities else ""
        has_unpriced = any(
            place.get("estimated_cost_vnd") is None or (place.get("estimated_cost_vnd") or 0) <= 0
            for place in top_places
        )
        price_note = (
            " Lưu ý: một số điểm chưa có thông tin giá niêm yết và trạng thái mở cửa từ dữ liệu mở cần kiểm tra lại trước khi ghé."
            if has_unpriced
            else " Thông tin giá tham khảo và tình trạng mở cửa được tổng hợp từ dữ liệu mở, bạn nên kiểm tra lại trước khi đi."
        )
        return (
            f"Dưới đây là {len(top_places)} gợi ý phù hợp nhất{area_note} cho yêu cầu của bạn: {names}."
            f"{price_note}"
        )
    
    def _fallback_response(self, message: str) -> str:
        """Fallback response khi không có agent nào"""
        message_lower = message.lower()
        
        if any(word in message_lower for word in ['khách sạn', 'hotel', 'nghỉ']):
            return "Tôi có thể giúp bạn tìm khách sạn phù hợp. Bạn muốn đi đâu và ngân sách như thế nào?"
        elif any(word in message_lower for word in ['nhà hàng', 'restaurant', 'ăn', 'ẩm thực']):
            return "Tôi có thể giúp bạn tìm nhà hàng ngon. Bạn muốn ăn ở đâu và loại món ăn nào?"
        elif any(word in message_lower for word in ['địa điểm', 'thăm quan', 'du lịch']):
            return "Tôi có thể giúp bạn tìm địa điểm du lịch thú vị. Bạn muốn đi đâu?"
        elif any(word in message_lower for word in ['lịch trình', 'kế hoạch', 'plan']):
            return "Tôi có thể giúp bạn tạo lịch trình du lịch. Hãy thử tính năng 'Tạo lịch trình' trên trang chủ!"
        else:
            return "Xin chào! Tôi là AI Assistant của Vi Vu. Tôi có thể giúp bạn tìm địa điểm, khách sạn, nhà hàng và tạo lịch trình du lịch. Bạn cần hỗ trợ gì?"


class ItineraryChatView(APIView):
    """
    Chat API để tạo lịch trình du lịch
    
    POST /api/v1/chat/itinerary/
    {
        "destination": "Hà Nội",
        "days": 3,
        "travelers": 2,
        "travel_style": "standard",
        "interests": ["văn hóa", "ẩm thực"]
    }
    """
    permission_classes = [AllowAny]
    serializer_class = ItineraryChatRequestSerializer
    
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.travel_chatbot = None
        self._initialize_chatbot()
    
    def _initialize_chatbot(self):
        """Khởi tạo Travel Chatbot"""
        try:
            from ml.travel_chatbot import get_travel_chatbot
            self.travel_chatbot = get_travel_chatbot(llm_provider='openai')
            logger.info("Travel Chatbot initialized for itinerary generation")
        except Exception as e:
            logger.warning(f"Travel Chatbot initialization failed: {e}")
            self.travel_chatbot = None
    
    def post(self, request):
        """Generate itinerary using chatbot"""
        serializer = ItineraryChatRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        try:
            destination = data['destination']
            days = data['days']
            travelers = data['travelers']
            travel_style = data['travel_style']
            interests = data.get('interests', [])
            
            if not self.travel_chatbot:
                return Response({
                    'error': 'Chatbot chưa được khởi tạo. Vui lòng kiểm tra API keys.'
                }, status=status.HTTP_503_SERVICE_UNAVAILABLE)
            
            # Generate itinerary
            result = self.travel_chatbot.suggest_itinerary(
                destination=destination,
                days=days,
                travelers=travelers,
                travel_style=travel_style,
                interests=interests
            )
            
            if 'error' in result:
                return Response({
                    'error': result['error']
                }, status=status.HTTP_500_INTERNAL_SERVER_ERROR)
            
            return Response({
                'status': 'success',
                'itinerary': result.get('itinerary', ''),
                'destination': destination,
                'days': days,
                'travelers': travelers,
                'travel_style': travel_style
            }, status=status.HTTP_200_OK)
            
        except Exception as e:
            logger.error(f"Error generating itinerary: {e}", exc_info=True)
            return Response({
                'error': 'Có lỗi xảy ra khi tạo lịch trình'
            }, status=status.HTTP_500_INTERNAL_SERVER_ERROR)
